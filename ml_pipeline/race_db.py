#!/usr/bin/env python3
"""race_db: レース別SQLite DB(PDCA#15)。race_id単位で出馬表・予測・買い目・結果・メモ・自己分析・進化バックログ・収集深度を管理する。

- スキーマは PDCA_LOG.md「PDCA#15 事前登録」のとおり(6表+補助2表)。`PRAGMA foreign_keys=ON`。
- **既存の予測・学習ロジックは変更しない**(run_pdca14のヘルパをimportして使うだけ)。本番ディレクトリ・モデルファイルには書かない。
- データの出所は過去データ(バックテスト)と収集パイプラインの出走登録のみ。未来レースの予想・結果・収支は捏造しない。
- 取り込みは冪等(同じ入力を再取り込みしても件数が変わらない)。
使い方: python3 race_db.py [--ingest-backtest] [--selftest]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

CACHE_DIR = Path(__file__).resolve().parent / ".cache"
DB_PATH = CACHE_DIR / "race_db.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS races (
    race_id TEXT PRIMARY KEY, race_date TEXT NOT NULL, post_time TEXT, basho TEXT, race_no INTEGER,
    race_name TEXT, grade TEXT, class_level TEXT, surface TEXT, distance_m INTEGER, head_count INTEGER,
    depth_level INTEGER NOT NULL DEFAULT 1 CHECK (depth_level BETWEEN 1 AND 3),
    status TEXT NOT NULL CHECK (status IN ('upcoming','settled')),
    source TEXT NOT NULL CHECK (source IN ('collection','backtest')),
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS race_entries (
    race_id TEXT NOT NULL REFERENCES races(race_id) ON DELETE CASCADE, umaban INTEGER NOT NULL,
    horse_id TEXT, horse_name TEXT, draw INTEGER, jockey TEXT, odds REAL, popularity INTEGER,
    model_prob REAL, market_prob REAL,
    mark TEXT NOT NULL DEFAULT '空' CHECK (mark IN ('◎','○','▲','△','軸','空')),
    ability TEXT CHECK (ability IN ('S','A','B','C','D')),
    finish_position INTEGER, passage TEXT,
    PRIMARY KEY (race_id, umaban)
);
CREATE TABLE IF NOT EXISTS race_bets_and_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT, race_id TEXT NOT NULL REFERENCES races(race_id) ON DELETE CASCADE,
    bet_type TEXT NOT NULL CHECK (bet_type IN ('単勝','複勝','三連単')),
    combos_json TEXT NOT NULL, points INTEGER NOT NULL, stake INTEGER NOT NULL,
    payout INTEGER, hit INTEGER, ev REAL, is_backtest INTEGER NOT NULL DEFAULT 1,
    UNIQUE (race_id, bet_type)
);
CREATE TABLE IF NOT EXISTS race_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, race_id TEXT NOT NULL REFERENCES races(race_id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('collection','memo','self')), body TEXT NOT NULL, created_at TEXT,
    UNIQUE (race_id, kind, body)
);
CREATE TABLE IF NOT EXISTS race_postmortems (
    race_id TEXT PRIMARY KEY REFERENCES races(race_id) ON DELETE CASCADE,
    tags_json TEXT NOT NULL, missing_attrs_json TEXT NOT NULL, summary TEXT NOT NULL,
    depth_before INTEGER NOT NULL, depth_after INTEGER NOT NULL, created_at TEXT
);
CREATE TABLE IF NOT EXISTS evolution_backlog (
    id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL UNIQUE, title TEXT NOT NULL, hypothesis TEXT NOT NULL,
    source_tags_json TEXT NOT NULL, evidence_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','shadow_testing','promoted','rejected')),
    leak_audit_passed INTEGER NOT NULL DEFAULT 0, guardrail_passed INTEGER NOT NULL DEFAULT 0, owner_approved INTEGER NOT NULL DEFAULT 0,
    created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS depth_ledger (
    condition_key TEXT PRIMARY KEY, depth_level INTEGER NOT NULL CHECK (depth_level BETWEEN 1 AND 3), updated_at TEXT
);
CREATE TABLE IF NOT EXISTS depth_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, condition_key TEXT NOT NULL, from_lv INTEGER NOT NULL, to_lv INTEGER NOT NULL,
    reason TEXT NOT NULL, race_id TEXT, at TEXT
);
CREATE INDEX IF NOT EXISTS idx_races_date ON races(race_date, race_no);
CREATE INDEX IF NOT EXISTS idx_entries_race ON race_entries(race_id);
"""


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(path) if path else DB_PATH
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def upsert_race(conn: sqlite3.Connection, d: dict) -> None:
    cols = ["race_id", "race_date", "post_time", "basho", "race_no", "race_name", "grade", "class_level", "surface",
            "distance_m", "head_count", "status", "source"]
    vals = [d.get(c) for c in cols] + [_now()]
    upd = ", ".join(f"{c}=excluded.{c}" for c in cols[1:])  # depth_levelは上書きしない(深度台帳の管理下)
    conn.execute(f"INSERT INTO races ({', '.join(cols)}, updated_at) VALUES ({', '.join('?' * (len(cols) + 1))}) "
                 f"ON CONFLICT(race_id) DO UPDATE SET {upd}, updated_at=excluded.updated_at", vals)


def upsert_entries(conn: sqlite3.Connection, race_id: str, entries: list[dict]) -> None:
    cols = ["umaban", "horse_id", "horse_name", "draw", "jockey", "odds", "popularity", "model_prob", "market_prob",
            "mark", "ability", "finish_position", "passage"]
    for e in entries:
        conn.execute(
            f"INSERT INTO race_entries (race_id, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))}) "
            f"ON CONFLICT(race_id, umaban) DO UPDATE SET {', '.join(f'{c}=excluded.{c}' for c in cols[1:])}",
            [race_id] + [e.get(c, "空" if c == "mark" else None) for c in cols])


def upsert_bet(conn: sqlite3.Connection, race_id: str, bet: dict) -> None:
    conn.execute(
        "INSERT INTO race_bets_and_results (race_id, bet_type, combos_json, points, stake, payout, hit, ev, is_backtest) "
        "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(race_id, bet_type) DO UPDATE SET combos_json=excluded.combos_json, "
        "points=excluded.points, stake=excluded.stake, payout=excluded.payout, hit=excluded.hit, ev=excluded.ev, is_backtest=excluded.is_backtest",
        (race_id, bet["bet_type"], json.dumps(bet["combos"], ensure_ascii=False), bet["points"], bet["stake"],
         bet.get("payout"), bet.get("hit"), bet.get("ev"), bet.get("is_backtest", 1)))


def add_note(conn: sqlite3.Connection, race_id: str, kind: str, body: str) -> None:
    conn.execute("INSERT OR IGNORE INTO race_notes (race_id, kind, body, created_at) VALUES (?,?,?,?)", (race_id, kind, body, _now()))


def get_depth(conn: sqlite3.Connection, condition_key: str) -> int:
    row = conn.execute("SELECT depth_level FROM depth_ledger WHERE condition_key=?", (condition_key,)).fetchone()
    return row["depth_level"] if row else 1


def set_depth(conn: sqlite3.Connection, condition_key: str, new_lv: int, reason: str, race_id: str | None = None) -> None:
    old = get_depth(conn, condition_key)
    conn.execute("INSERT INTO depth_ledger (condition_key, depth_level, updated_at) VALUES (?,?,?) "
                 "ON CONFLICT(condition_key) DO UPDATE SET depth_level=excluded.depth_level, updated_at=excluded.updated_at",
                 (condition_key, new_lv, _now()))
    conn.execute("INSERT INTO depth_history (condition_key, from_lv, to_lv, reason, race_id, at) VALUES (?,?,?,?,?,?)",
                 (condition_key, old, new_lv, reason, race_id, _now()))


# ── 進化バックログと昇格ゲート ─────────────────────────────────────────────
def upsert_backlog(conn: sqlite3.Connection, key: str, title: str, hypothesis: str, source_tags: list[str], evidence_count: int) -> bool:
    """起票(keyで冪等)。新規ならTrue。既存は証拠件数のみ更新し、状態・フラグは変えない。"""
    row = conn.execute("SELECT id FROM evolution_backlog WHERE key=?", (key,)).fetchone()
    if row:
        conn.execute("UPDATE evolution_backlog SET evidence_count=?, updated_at=? WHERE key=?", (evidence_count, _now(), key))
        return False
    conn.execute("INSERT INTO evolution_backlog (key, title, hypothesis, source_tags_json, evidence_count, status, created_at, updated_at) "
                 "VALUES (?,?,?,?,?, 'proposed', ?, ?)",
                 (key, title, hypothesis, json.dumps(source_tags, ensure_ascii=False), evidence_count, _now(), _now()))
    return True


class PromotionRefused(Exception):
    """昇格条件(リーク監査・ガードレール・オーナー承認)を満たさない昇格要求。"""


def promote(conn: sqlite3.Connection, key: str) -> None:
    """バックログ項目を本番昇格扱いにする。**リーク監査通過・ガードレール通過・オーナー承認が全て1でなければ拒否**。
    ここでは状態を'promoted'にするだけで、モデルファイル・本番ディレクトリには一切触れない(重みの変更は別サイクルで人が行う)。"""
    row = conn.execute("SELECT * FROM evolution_backlog WHERE key=?", (key,)).fetchone()
    if row is None:
        raise PromotionRefused(f"未登録のキー: {key}")
    missing = [n for n, c in (("リーク監査", "leak_audit_passed"), ("ガードレール", "guardrail_passed"), ("オーナー承認", "owner_approved")) if not row[c]]
    if missing:
        raise PromotionRefused(f"昇格不可({key}): {'・'.join(missing)}が未通過")
    conn.execute("UPDATE evolution_backlog SET status='promoted', updated_at=? WHERE key=?", (_now(), key))


# ── 取り込み(バックテスト・出走登録) ──────────────────────────────────────
def _marks(hs: list[dict], fixed: int | None) -> dict[int, tuple[str, str]]:
    """馬番→(印, 能力S〜D)。model確率の順位: 1位◎/S、2位○/A、3位▲/A、4〜5位△/B・4〜6位B、7〜10位C、他D。軸は2着固定馬F。"""
    order = sorted(hs, key=lambda h: (-h["p"], h["umaban"]))
    out = {}
    for i, h in enumerate(order, 1):
        mark = {1: "◎", 2: "○", 3: "▲", 4: "△", 5: "△"}.get(i, "空")
        ability = "S" if i == 1 else "A" if i <= 3 else "B" if i <= 6 else "C" if i <= 10 else "D"
        out[h["umaban"]] = ("軸" if h["umaban"] == fixed else mark, ability)
    return out


def _pay(entries: list[dict] | None, picks: list[tuple]) -> int | None:
    if not isinstance(entries, list):
        return None
    return sum(e["yen"] for pick in picks for e in entries if tuple(e["h"]) == pick)


def ingest_backtest(conn: sqlite3.Connection, tag: str = "pdca9", limit: int | None = None) -> dict:
    """系統Cの①線形のTest予測を、レース別にDBへ取り込む(冪等)。払戻が未取得のレース・券種は精算せずhit/payoutをNULLにする。"""
    from fetch_historical_results import RACE_CACHE_PATH, load_json_cache
    from fetch_payouts import load_cache as load_pay
    from fetch_sanrentan import load_cache as load_tan3
    from run_pdca4 import preds_cache_path
    import run_pdca14 as p14
    with open(preds_cache_path(tag, "win", "mod"), encoding="utf-8") as fh:
        cache = json.load(fh)
    models = cache["scopes"]["全レース版"]["models"]
    name = next(k for k in models if k.startswith("①"))
    by_race: dict[str, list[dict]] = {}
    for w in models[name]:
        for r in w["test"]:
            by_race.setdefault(r["race_id"], []).append(r)
    races, pay, tan3 = load_json_cache(RACE_CACHE_PATH), load_pay(), load_tan3()
    hist = p14.build_history(races)
    stats = {"test_races": len(by_race), "ingested": 0, "skipped_unmapped": 0, "entries": 0, "bets": 0, "sanrentan_settled": 0}
    for rid in sorted(by_race)[: limit or None]:
        race = races.get(rid, {})
        hs = p14.attach_horses(by_race[rid], race)
        if hs is None:
            stats["skipped_unmapped"] += 1
            continue
        info = {h["umaban"]: h for h in race["horses"] if h.get("horse_id")}
        pr = p14.prepare(hs)
        fixed = p14.choose_fixed(pr, race["race_date"], hist) if pr else None
        marks = _marks(pr, fixed)
        upsert_race(conn, {"race_id": rid, "race_date": race["race_date"], "post_time": None, "basho": race.get("basho"),
                           "race_no": int(rid[-2:]), "race_name": race.get("race_name"), "grade": race.get("grade"),
                           "class_level": race.get("class_level"), "surface": race.get("surface"),
                           "distance_m": race.get("distance_m"), "head_count": race.get("head_count"),
                           "status": "settled", "source": "backtest"})
        pmap = {h["umaban"]: h for h in pr}
        entries = []
        for h in hs:
            u, i = h["umaban"], info[h["umaban"]]
            mk, ab = marks.get(u, ("空", None))
            entries.append({"umaban": u, "horse_id": h["horse_id"], "horse_name": i.get("horse_name"), "draw": i.get("draw"),
                            "jockey": i.get("jockey_name"), "odds": h["odds"], "popularity": i.get("popularity"),
                            "model_prob": pmap[u]["p"] if u in pmap else None, "market_prob": pmap[u]["q"] if u in pmap else None,
                            "mark": mk, "ability": ab, "finish_position": i.get("finish_position") if isinstance(i.get("finish_position"), int) else None,
                            "passage": i.get("passage")})
        upsert_entries(conn, rid, entries)
        stats["entries"] += len(entries)
        # 推奨買い目: 単勝◎・複勝◎、三連単M1(#14)。払戻が取得済みのものだけ精算
        if pr:
            top = sorted(pr, key=lambda h: (-h["p"], h["umaban"]))[0]["umaban"]
            p = pay.get(rid) if isinstance(pay.get(rid), dict) and "error" not in pay.get(rid, {}) else None
            for bet_type, key in (("単勝", "tansho"), ("複勝", "fukusho")):
                payout = _pay(p.get(key), [(top,)]) if p else None
                upsert_bet(conn, rid, {"bet_type": bet_type, "combos": [[top]], "points": 1, "stake": 100, "payout": payout,
                                       "hit": None if payout is None else int(payout > 0), "ev": None})
                stats["bets"] += 1
            combos = p14.build_formation(pr, race["race_date"], hist, "model", True)
            if combos:
                evs = []
                for a, f, c in combos:
                    pm, pp = p14.harville({h["umaban"]: h["q"] for h in pr}, a, f, c), p14.harville({h["umaban"]: h["p"] for h in pr}, a, f, c)
                    evs.append(pp * p14.PAYOUT_RATE / pm)
                payout = _pay(tan3.get(rid), [tuple(c) for c in combos])
                upsert_bet(conn, rid, {"bet_type": "三連単", "combos": [list(c) for c in combos], "points": len(combos),
                                       "stake": 100 * len(combos), "payout": payout,
                                       "hit": None if payout is None else int(payout > 0), "ev": sum(evs) / len(evs)})
                stats["bets"] += 1
                stats["sanrentan_settled"] += payout is not None
        stats["ingested"] += 1
    conn.commit()
    return stats


_ITEM = re.compile(r'<li class="RaceList_DataItem')


def parse_upcoming_list(html: str, ymd: str) -> list[dict]:
    """収集パイプライン(discovery)と同じ一覧HTMLから、出走登録済みレースの予定(名称含む)を取る。結果・予想は付けない。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent / "collection_pipeline"))
    import discovery  # collection_pipeline/(読み取りのみ。変更しない)
    out = []
    chunks = _ITEM.split(html)[1:]
    for r, chunk in zip(discovery.parse_race_list(html, ymd), chunks):
        m = re.search(r'<span class="ItemTitle">([^<]*)</span>', chunk)
        out.append({"race_id": r["race_id"], "race_date": r["race_date"], "post_time": r["post_time"], "basho": r["basho"],
                    "race_no": int(r["race_id"][-2:]), "race_name": m.group(1).strip() if m else None, "grade": r["grade"],
                    "class_level": None, "surface": {"芝": "turf", "ダート": "dirt"}.get(r["surface"], r["surface"]), "distance_m": r["distance_m"], "head_count": None,
                    "status": "upcoming", "source": "collection"})
    return out


def ingest_upcoming(conn: sqlite3.Connection, races: list[dict]) -> int:
    for r in races:
        assert r["status"] == "upcoming", "未来レースは予定のみ(結果・予想を入れない)"
        upsert_race(conn, r)
    conn.commit()
    return len(races)


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in
            ("races", "race_entries", "race_bets_and_results", "race_notes", "race_postmortems", "evolution_backlog", "depth_ledger", "depth_history")}


def integrity(conn: sqlite3.Connection) -> dict:
    return {"integrity_check": conn.execute("PRAGMA integrity_check").fetchone()[0],
            "foreign_key_check": [tuple(r) for r in conn.execute("PRAGMA foreign_key_check").fetchall()]}


def selftest() -> None:
    conn = connect(":memory:")
    assert {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")} >= {
        "races", "race_entries", "race_bets_and_results", "race_notes", "race_postmortems", "evolution_backlog", "depth_ledger", "depth_history"}
    race = {"race_id": "R1", "race_date": "2025-01-05", "basho": "中山", "race_no": 11, "race_name": "テスト賞", "grade": "G3",
            "surface": "turf", "distance_m": 2000, "head_count": 3, "status": "settled", "source": "backtest"}
    upsert_race(conn, race)
    entries = [{"umaban": u, "horse_id": f"h{u}", "horse_name": f"馬{u}", "draw": u, "odds": 2.0 * u, "model_prob": 0.3, "mark": "◎" if u == 1 else "空",
                "ability": "S" if u == 1 else "D", "finish_position": u} for u in (1, 2, 3)]
    upsert_entries(conn, "R1", entries)
    upsert_bet(conn, "R1", {"bet_type": "単勝", "combos": [[1]], "points": 1, "stake": 100, "payout": 200, "hit": 1})
    add_note(conn, "R1", "memo", "メモ")
    add_note(conn, "R1", "memo", "メモ")  # 重複は無視(冪等)
    before = counts(conn)
    upsert_race(conn, race); upsert_entries(conn, "R1", entries)  # noqa: E702
    upsert_bet(conn, "R1", {"bet_type": "単勝", "combos": [[1]], "points": 1, "stake": 100, "payout": 200, "hit": 1})
    assert counts(conn) == before and before["race_notes"] == 1, "再取り込みで件数が変わらない(冪等)"
    assert integrity(conn) == {"integrity_check": "ok", "foreign_key_check": []}
    # 参照整合性: 存在しないレースへの出馬表は拒否される
    try:
        upsert_entries(conn, "NONE", entries[:1])
        raise SystemExit("外部キー違反を検出できていない")
    except sqlite3.IntegrityError:
        pass
    # CHECK制約: 不正な印・深度は拒否
    for bad in ({"umaban": 9, "mark": "X"},):
        try:
            upsert_entries(conn, "R1", [bad])
            raise SystemExit("不正な印を拒否できていない")
        except sqlite3.IntegrityError:
            pass
    try:
        conn.execute("UPDATE races SET depth_level=4")
        raise SystemExit("深度範囲外を拒否できていない")
    except sqlite3.IntegrityError:
        pass
    # 深度台帳
    assert get_depth(conn, "turf-1801-2200-重賞") == 1
    set_depth(conn, "turf-1801-2200-重賞", 2, "テスト", "R1")
    assert get_depth(conn, "turf-1801-2200-重賞") == 2
    h = conn.execute("SELECT from_lv, to_lv FROM depth_history").fetchone()
    assert (h["from_lv"], h["to_lv"]) == (1, 2)
    # バックログの冪等起票と昇格ゲート
    assert upsert_backlog(conn, "attr:前後半3F", "新属性仮説", "仮説", ["展開読み違い"], 5) is True
    assert upsert_backlog(conn, "attr:前後半3F", "新属性仮説", "仮説", ["展開読み違い"], 7) is False
    assert conn.execute("SELECT COUNT(*), MAX(evidence_count) FROM evolution_backlog").fetchone()[:] == (1, 7)
    for flags in ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 1)):  # どれか欠けると拒否
        conn.execute("UPDATE evolution_backlog SET leak_audit_passed=?, guardrail_passed=?, owner_approved=?", flags)
        try:
            promote(conn, "attr:前後半3F")
            raise SystemExit(f"昇格ゲートを通過してしまった: {flags}")
        except PromotionRefused:
            pass
    conn.execute("UPDATE evolution_backlog SET leak_audit_passed=1, guardrail_passed=1, owner_approved=1")
    promote(conn, "attr:前後半3F")
    assert conn.execute("SELECT status FROM evolution_backlog").fetchone()[0] == "promoted"
    # 未来レースに結果を入れない
    try:
        ingest_upcoming(conn, [{**race, "race_id": "R2", "status": "settled"}])
        raise SystemExit("未来レースにsettledを許してしまった")
    except AssertionError:
        pass
    # 印・能力の割当
    pr = [{"umaban": u, "p": p} for u, p in zip(range(1, 13), (.3, .2, .15, .1, .08, .06, .04, .03, .02, .01, .005, .005))]
    mk = _marks(pr, fixed=3)
    assert mk[1] == ("◎", "S") and mk[2] == ("○", "A") and mk[3] == ("軸", "A") and mk[4][0] == "△" and mk[5] == ("△", "B")
    assert mk[7] == ("空", "C") and mk[11][1] == "D"
    # 出走予定の解析(実HTMLの保存物があれば)
    fx = CACHE_DIR / "_racelist_race_20261206.html"
    if fx.exists():
        up = parse_upcoming_list(fx.read_text(encoding="utf-8", errors="ignore"), "20261206")
        assert len(up) == 1 and up[0]["race_name"] == "チャンピオン" and up[0]["grade"] == "G1" and up[0]["status"] == "upcoming", up
        assert up[0]["surface"] == "dirt", "出走予定の馬場は他の行と同じturf/dirtに正規化する(日本語表記のままだと条件キー・画面表示が壊れる)"
    print("race_db.py 自己テストOK(スキーマ・冪等・外部キー/CHECK・深度台帳・バックログと昇格ゲート・印と能力・出走予定)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--ingest-backtest", action="store_true")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    if a.selftest:
        selftest()
        sys.exit(0)
    conn = connect()
    if a.ingest_backtest:
        print(ingest_backtest(conn, limit=a.limit))
        fx = CACHE_DIR / "_racelist_race_20261206.html"
        if fx.exists():
            print("upcoming:", ingest_upcoming(conn, parse_upcoming_list(fx.read_text(encoding="utf-8", errors="ignore"), "20261206")))
    print(counts(conn), integrity(conn))
