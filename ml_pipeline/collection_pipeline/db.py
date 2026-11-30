#!/usr/bin/env python3
"""collection-pipeline db: 状態・監査ログをSQLite 1ファイルに集約する。

設計方針(持ち主承認の設計案v2): JSONLの素朴な追記ではなく、SQLiteのトランザクションで
5分おきcronの多重起動・同時書き込みに対しても壊れないようにする。
fetched_at < post_time の検証をINSERT前に強制し、違反時は例外で止める
(CLAUDE.mdの「異常なら止める」方針、build_features.assert_no_leakと同じ発想)。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / ".cache" / "collection" / "pipeline_state.db"

PHASE_COLUMNS = ["phase1_status", "phase2_status", "phase3a_status", "phase3b_status", "phase3c_status"]
PHASE_NAME_TO_COLUMN = {
    "phase1": "phase1_status", "phase2": "phase2_status",
    "phase3a": "phase3a_status", "phase3b": "phase3b_status", "phase3c": "phase3c_status",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS races (
    race_id TEXT PRIMARY KEY,
    race_date TEXT NOT NULL,
    post_time TEXT,
    grade TEXT,
    basho TEXT,
    surface TEXT,
    distance_m INTEGER,
    phase1_status TEXT NOT NULL DEFAULT 'pending',
    phase2_status TEXT NOT NULL DEFAULT 'pending',
    phase3a_status TEXT NOT NULL DEFAULT 'pending',
    phase3b_status TEXT NOT NULL DEFAULT 'pending',
    phase3c_status TEXT NOT NULL DEFAULT 'pending',
    final_status TEXT NOT NULL DEFAULT 'pending',
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS fetch_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_id TEXT NOT NULL,
    phase TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    post_time TEXT,
    lead_time_sec INTEGER,
    ok INTEGER NOT NULL,
    error TEXT
);
"""


def connect(db_path: Path | str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def upsert_race(
    conn: sqlite3.Connection, race_id: str, race_date: str,
    post_time: str | None = None, grade: str | None = None,
    basho: str | None = None, surface: str | None = None, distance_m: int | None = None,
) -> None:
    """レースをDBへ登録する(冪等: 既に存在する場合はフェーズ状態を変更せず、
    メタ情報(post_time等、Phase1で判明する情報)だけを更新する)。
    """
    conn.execute(
        """
        INSERT INTO races (race_id, race_date, post_time, grade, basho, surface, distance_m, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(race_id) DO UPDATE SET
            post_time=COALESCE(excluded.post_time, races.post_time),
            grade=COALESCE(excluded.grade, races.grade),
            basho=COALESCE(excluded.basho, races.basho),
            surface=COALESCE(excluded.surface, races.surface),
            distance_m=COALESCE(excluded.distance_m, races.distance_m),
            updated_at=excluded.updated_at
        """,
        (race_id, race_date, post_time, grade, basho, surface, distance_m, config.now_jst().isoformat()),
    )
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))
    conn.commit()


def mark_phase_status(conn: sqlite3.Connection, race_id: str, phase: str, status: str) -> None:
    """phase: "phase1"/"phase2"/"phase3a"/"phase3b"/"phase3c"。status: "pending"/"done"/"failed"。"""
    column = PHASE_NAME_TO_COLUMN[phase]
    conn.execute(
        f"UPDATE races SET {column} = ?, updated_at = ? WHERE race_id = ?",  # noqa: S608 (列名は固定辞書から)
        (status, config.now_jst().isoformat(), race_id),
    )
    conn.commit()


def mark_final_status(conn: sqlite3.Connection, race_id: str, status: str) -> None:
    """status: "ok"/"SKIPPED_STALE"。Phase3完了後の最終状態(安全スキップ判定の結果)。"""
    conn.execute(
        "UPDATE races SET final_status = ?, updated_at = ? WHERE race_id = ?",
        (status, config.now_jst().isoformat(), race_id),
    )
    conn.commit()


def record_fetch_audit(
    conn: sqlite3.Connection, race_id: str, phase: str,
    fetched_at: datetime, post_time: datetime | None, ok: bool, error: str | None = None,
) -> None:
    """fetched_at < post_time を強制検証してから記録する(発走後取得の混入防止)。
    post_time不明(Phase1実行時点ではまだ無いことがある)の場合は検証をスキップする。
    """
    lead_time_sec = None
    if post_time is not None:
        assert fetched_at < post_time, (
            f"リーク検出: race_id={race_id} phase={phase} の取得時刻({fetched_at})が"
            f"発走時刻({post_time})以降になっている(発走後取得の混入)"
        )
        lead_time_sec = int((post_time - fetched_at).total_seconds())
    conn.execute(
        "INSERT INTO fetch_audit (race_id, phase, fetched_at, post_time, lead_time_sec, ok, error) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (race_id, phase, fetched_at.isoformat(), post_time.isoformat() if post_time else None,
         lead_time_sec, 1 if ok else 0, error),
    )
    conn.commit()


def get_active_races(conn: sqlite3.Connection) -> list[dict]:
    """final_statusがまだ確定していない(pending)レースの一覧を返す。"""
    rows = conn.execute("SELECT * FROM races WHERE final_status = 'pending'").fetchall()
    return [dict(r) for r in rows]


def get_done_phases(race_row: dict) -> set[str]:
    """races行(dict)から、status='done'のフェーズ名集合を作る(phase_windows.due_phasesへ渡す形式)。"""
    return {name for name, col in PHASE_NAME_TO_COLUMN.items() if race_row.get(col) == "done"}


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "test.db"
        conn = connect(db_path)

        upsert_race(conn, "r1", "2026-12-06", post_time="2026-12-06T15:40:00", grade="G1")
        active = get_active_races(conn)
        assert len(active) == 1 and active[0]["race_id"] == "r1"
        assert active[0]["final_status"] == "pending"
        assert get_done_phases(active[0]) == set(), "初期状態ではどのフェーズも完了していないはず"
        print(f"upsert_race/get_active_races: 新規登録1件を確認 {active[0]}")

        # 冪等性: 同じrace_idで再度upsertしても新しい行は増えず、メタ情報は更新されるはず
        upsert_race(conn, "r1", "2026-12-06", post_time="2026-12-06T16:00:00", grade="G1")
        active2 = get_active_races(conn)
        assert len(active2) == 1, "同じrace_idの再登録で行が増えてはいけない(冪等性)"
        assert active2[0]["post_time"] == "2026-12-06T16:00:00", "メタ情報は更新されるはず"
        print("upsert_race(冪等性): 同一race_idの再登録で行が増えず、メタ情報のみ更新されることを確認")

        mark_phase_status(conn, "r1", "phase1", "done")
        active3 = get_active_races(conn)[0]
        assert get_done_phases(active3) == {"phase1"}, active3
        print("mark_phase_status: phase1完了が正しく反映されることを確認")

        # record_fetch_audit: 発走前取得は正常に記録されるはず
        record_fetch_audit(
            conn, "r1", "phase1",
            fetched_at=datetime(2026, 12, 2, 9, 0), post_time=datetime(2026, 12, 6, 15, 40), ok=True,
        )
        audit_rows = conn.execute("SELECT * FROM fetch_audit WHERE race_id='r1'").fetchall()
        assert len(audit_rows) == 1 and audit_rows[0]["ok"] == 1
        assert audit_rows[0]["lead_time_sec"] > 0
        print(f"record_fetch_audit(正常系): lead_time_sec={audit_rows[0]['lead_time_sec']}秒を記録")

        # record_fetch_audit: 発走後取得(リーク)は例外で止まるはず
        try:
            record_fetch_audit(
                conn, "r1", "phase3c",
                fetched_at=datetime(2026, 12, 6, 16, 0), post_time=datetime(2026, 12, 6, 15, 40), ok=True,
            )
            raise RuntimeError("発走後取得のリークを検知できていない(自己テスト失敗)")
        except AssertionError:
            print("record_fetch_audit: 発走後取得(リーク)を正しく検知してAssertionErrorを出すことを確認")

        mark_final_status(conn, "r1", "SKIPPED_STALE")
        assert get_active_races(conn) == [], "final_statusが確定したレースはactiveから外れるはず"
        print("mark_final_status: final_status確定後はget_active_racesから除外されることを確認")

        conn.close()

    print("collection_pipeline/db.py 自己テストすべてOK")
