#!/usr/bin/env python3
"""race-db: レース単位の運用状態を1つのSQLiteに集約する(PDCA#15)。

設計方針(PDCA_LOG.md PDCA#15事前登録を参照):
- 本番ディレクトリ(methodology/ data/races/ scripts/)は読み取りのみ。書き込み・変更は一切しない。
- 「本番の仮想投資対象」= ディレクトリ名に「テスト」を含まず、かつ等級がG1/G2/G3であるレースのみ
  (CLAUDE.mdの対象定義そのもの)。1勝クラス等の量優先テスト収集・手順テストは自動的に除外される。
- 未確定・未取得の項目はダミー値で埋めず、None(JSON化時はnull)または状態文字列"scheduled"/"unknown"を使う。
- netkeibaへの実フェッチは、未来レース(collection_pipeline由来)のshutuba.html取得のみ。
  1レース1回まで(.cache/race_db_shutuba/{race_id}.jsonにキャッシュし、再実行時は再フェッチしない)。
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ML_ROOT = Path(__file__).resolve().parent
DEFAULT_DB_PATH = ML_ROOT / ".cache" / "race_db.sqlite3"
SHUTUBA_CACHE_DIR = ML_ROOT / ".cache" / "race_db_shutuba"

sys.path.insert(0, str(ML_ROOT / "collection_pipeline"))
import phase_windows  # noqa: E402
import config as cp_config  # noqa: E402 (collection_pipeline/config.py、JST統一のnow_jst()を再利用)

SCHEMA = """
CREATE TABLE IF NOT EXISTS races (
    race_id TEXT PRIMARY KEY,
    race_date TEXT,
    post_time TEXT,
    basho TEXT,
    race_number TEXT,
    race_name TEXT,
    grade TEXT,
    surface TEXT,
    distance_m INTEGER,
    head_count INTEGER,
    timeline_json TEXT,
    final_status TEXT,
    source TEXT,
    synced_at TEXT
);
CREATE TABLE IF NOT EXISTS race_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_id TEXT NOT NULL,
    umaban INTEGER,
    waku INTEGER,
    horse_name TEXT,
    horse_id TEXT,
    jockey_name TEXT,
    trainer_name TEXT,
    odds REAL,
    popularity INTEGER,
    mark TEXT,
    is_second_fix INTEGER DEFAULT 0,
    model_prob REAL,
    ev REAL,
    rank_label TEXT,
    source TEXT
);
CREATE TABLE IF NOT EXISTS race_bets_and_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_id TEXT NOT NULL,
    bet_type TEXT,
    picks_summary TEXT,
    stake INTEGER,
    payout INTEGER,
    hit INTEGER,
    finish_1 TEXT,
    finish_2 TEXT,
    finish_3 TEXT,
    settled INTEGER DEFAULT 0,
    source TEXT
);
CREATE TABLE IF NOT EXISTS race_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_id TEXT NOT NULL,
    note_text TEXT,
    source TEXT,
    created_at TEXT
);
"""

RANK_THRESHOLDS = (("S", 0.25), ("A", 0.18), ("B", 0.12), ("C", 0.07))


def rank_label(model_prob: float | None) -> str | None:
    """model_probからS〜Dランクを決める固定規則(PDCA#15事前登録、事後変更しない)。"""
    if model_prob is None:
        return None
    for label, threshold in RANK_THRESHOLDS:
        if model_prob >= threshold:
            return label
    return "D"


def connect(db_path: Path | str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def reset_tables(conn: sqlite3.Connection) -> None:
    """全同期(sync_all)前に、派生テーブルを空にする(冪等な再構築のため)。"""
    for table in ("races", "race_entries", "race_bets_and_results", "race_notes"):
        conn.execute(f"DELETE FROM {table}")  # noqa: S608 (固定テーブル名のみ)
    conn.commit()


# ── 本番ディレクトリ(data/races/, methodology/feedback_log.md, data/stats/)の読み取り専用パース ──

_RACE_ID_RE = re.compile(r"race_id[:\s]+(\d{12})")
_GRADE_RE = re.compile(r"[（(]\s*(G[123]|J\.?G[123])\s*[,、)）]")
_POST_TIME_RE = re.compile(r"発走\s*(\d{1,2}):(\d{2})")
_SURFACE_DIST_RE = re.compile(r"(芝|ダート|ダ)\s*(\d{3,4})\s*m")
_BASHO_RACE_RE = re.compile(
    r"(札幌|函館|福島|新潟|東京|中山|中京|京都|阪神|小倉)\s*(\d{1,2})R"
)
_HEAD_COUNT_RE = re.compile(r"(\d{1,2})頭")

_MARKS_ROW_RE = re.compile(
    r"^\|\s*([◎○▲△☆]|注)\s*\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*(\d+)人気\s*\|\s*([\d.]+)倍?\s*\|\s*(-|[\d.]+)%?\s*\|",
    re.MULTILINE,
)
_BUY_SECTION_RE = re.compile(r"^## 買い目[^\n]*\n(.+?)(?=\n## |\Z)", re.MULTILINE | re.DOTALL)
_BUY_FALLBACK_RE = re.compile(r"\*\*[^\n]*(単勝|複勝|馬連|ワイド|馬単|三連単|三連複)[^\n]*\*\*")


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def parse_race_meta(collection_text: str | None, prediction_text: str | None) -> dict:
    """collection.md優先・prediction.mdを補完に使い、見つからない項目はNoneのまま返す。"""
    combined = "\n".join(t for t in (collection_text, prediction_text) if t)
    head = "\n".join(combined.splitlines()[:25])

    race_id_m = _RACE_ID_RE.search(head) or _RACE_ID_RE.search(combined)
    grade_m = _GRADE_RE.search(head) or _GRADE_RE.search(combined)
    post_m = _POST_TIME_RE.search(head) or _POST_TIME_RE.search(combined)
    surf_m = _SURFACE_DIST_RE.search(head) or _SURFACE_DIST_RE.search(combined)
    basho_m = _BASHO_RACE_RE.search(head) or _BASHO_RACE_RE.search(combined)
    head_m = _HEAD_COUNT_RE.search(head)  # 全文フォールバックは誤検出(本文中の「N頭」言及)の恐れがあるため不使用

    surface = None
    if surf_m:
        surface = "turf" if surf_m.group(1) == "芝" else "dirt"

    return {
        "race_id": race_id_m.group(1) if race_id_m else None,
        "grade": grade_m.group(1).replace(".", "") if grade_m else None,
        "post_time_hhmm": (f"{int(post_m.group(1)):02d}:{post_m.group(2)}") if post_m else None,
        "surface": surface,
        "distance_m": int(surf_m.group(2)) if surf_m else None,
        "basho": basho_m.group(1) if basho_m else None,
        "race_number": basho_m.group(2) if basho_m else None,
        "head_count": int(head_m.group(1)) if head_m else None,
    }


def parse_race_name(h1_line: str | None) -> str | None:
    """prediction.md/collection.mdのH1見出しからレース名だけを取り出す
    (末尾の「collection.md」「prediction.md」「（日付）」「2026」等の定型語を除去)。
    """
    if not h1_line:
        return None
    text = h1_line.lstrip("# ").strip()
    text = re.sub(r"\s*(collection|prediction)\.md\s*$", "", text)
    text = re.sub(r"[（(]\d{4}-\d{2}-\d{2}[）)]", "", text)
    text = re.sub(r"^#\s*収集ファイル.*", "", text)
    text = re.sub(r"2026(?!年)", "", text)  # 「菊花賞2026」等の年サフィックス
    return text.strip() or None


def parse_marks(prediction_text: str | None) -> list[dict]:
    """「| 印 | 馬番 | 馬名 | 人気 | オッズ | 勝率見込み | 使った型 |」形式の表を解析する。"""
    if not prediction_text:
        return []
    out = []
    for m in _MARKS_ROW_RE.finditer(prediction_text):
        mark, umaban, name, ninki, odds, prob = m.groups()
        model_prob = None if prob == "-" else float(prob) / 100.0
        out.append({
            "mark": mark,
            "umaban": int(umaban),
            "horse_name": name.strip(),
            "popularity": int(ninki),
            "odds": float(odds),
            "model_prob": model_prob,
            "rank_label": rank_label(model_prob),
        })
    return out


def parse_buy_section(prediction_text: str | None) -> str | None:
    if not prediction_text:
        return None
    m = _BUY_SECTION_RE.search(prediction_text)
    if m:
        return m.group(1).strip()
    m2 = _BUY_FALLBACK_RE.search(prediction_text)
    return m2.group(0).strip("*") if m2 else None


_FEEDBACK_BLOCK_RE = re.compile(r"^### (.+?)（(\d{4}-\d{2}-\d{2})）\n(.+?)(?=\n### |\Z)", re.MULTILINE | re.DOTALL)
_FINISH_RE = re.compile(r"(\d)着(\d+)番([^（／\n]+)")
_NOTE_LINE_RE = re.compile(r"^- (当たった読み|外れた読み): (.+)$", re.MULTILINE)


def parse_feedback_log(feedback_text: str | None) -> dict[str, dict]:
    """methodology/feedback_log.mdの「### <レース名>（<日付>）」ブロックをrace_name+dateキーで返す。
    1〜3着・当たった読み/外れた読みのみを抽出する(要約・創作はしない、原文をそのまま使う)。
    """
    if not feedback_text:
        return {}
    out: dict[str, dict] = {}
    for m in _FEEDBACK_BLOCK_RE.finditer(feedback_text):
        race_name, date, body = m.group(1).strip(), m.group(2), m.group(3)
        finishes = {int(pos): f"{umaban}番{name.strip()}" for pos, umaban, name in _FINISH_RE.findall(body)}
        notes = [{"label": label, "text": text.strip()} for label, text in _NOTE_LINE_RE.findall(body)]
        out[f"{race_name}|{date}"] = {"finishes": finishes, "notes": notes}
    return out


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


# ── タイムライン(6ステップ) ──

TIMELINE_STEPS = [
    ("scouting", "枠順・オッズ偵察"),
    ("feature_training", "特徴量調教"),
    ("final_workout", "AI最終追い切り(予測)"),
    ("bet_lock", "買い目確定"),
    ("post", "発走"),
    ("settlement", "結果・賞金精算"),
]


def build_timeline_production(
    has_collection: bool, has_prediction: bool, has_buy: bool, settled: bool,
    post_dt: datetime | None, now: datetime,
) -> list[dict]:
    done = {
        "scouting": has_collection,
        "feature_training": True,  # システム単位: PDCA#4〜#14で学習済み、レース毎の再学習は無い
        "final_workout": has_prediction,
        "bet_lock": has_buy or settled,
        "post": bool(post_dt and now > post_dt),
        "settlement": settled,
    }
    scheduled = {
        "scouting": None,
        "feature_training": None,
        "final_workout": "発走当日(時刻未定、固定ルール無し)",
        "bet_lock": "発走当日(時刻未定、固定ルール無し)",
        "post": post_dt.isoformat() if post_dt else None,
        "settlement": None,
    }
    return _assemble_timeline(done, scheduled)


def build_timeline_collection_pipeline(cp_race_row: dict, now: datetime) -> list[dict]:
    post_dt = datetime.fromisoformat(cp_race_row["post_time"]) if cp_race_row.get("post_time") else None
    grade = cp_race_row.get("grade")
    p1 = phase_windows.compute_phase1_window(post_dt) if post_dt else {}
    p2 = phase_windows.compute_phase2_windows(post_dt, grade) if post_dt else {}
    scouting_done = cp_race_row.get("phase1_status") == "done" or cp_race_row.get("phase2_status") == "done"
    scouting_sched = None
    if not scouting_done and p1:
        scouting_sched = f"Phase1予定 {p1['primary'].isoformat()} / Phase2予定 {p2['primary'].isoformat()}"
    done = {
        "scouting": scouting_done,
        "feature_training": True,
        "final_workout": False,
        "bet_lock": False,
        "post": bool(post_dt and now > post_dt),
        "settlement": False,
    }
    scheduled = {
        "scouting": scouting_sched,
        "feature_training": None,
        "final_workout": "未定(出走登録公開後)",
        "bet_lock": "未定(出走登録公開後)",
        "post": post_dt.isoformat() if post_dt else None,
        "settlement": None,
    }
    return _assemble_timeline(done, scheduled)


def _assemble_timeline(done: dict[str, bool], scheduled: dict[str, str | None]) -> list[dict]:
    steps = []
    prior_incomplete = False
    for key, label in TIMELINE_STEPS:
        is_done = done[key]
        if is_done:
            status = "done"
        elif not prior_incomplete:
            status = "in_progress"
        else:
            status = "scheduled"
        if not is_done:
            prior_incomplete = True
        steps.append({"step": key, "label": label, "status": status, "scheduled_at": scheduled[key]})
    return steps


# ── 本番(data/races/)からの同期 ──

PRODUCTION_GRADES = {"G1", "G2", "G3"}


GRADE_CACHE_PATH = ML_ROOT / ".cache" / "race_grade_cache.json"
_RESULT_TITLE_GRADE_RE = re.compile(r"\((J?G[1-3])\)")


def _load_grade_cache() -> dict:
    if not GRADE_CACHE_PATH.exists():
        return {}
    return json.loads(GRADE_CACHE_PATH.read_text(encoding="utf-8"))


def fetch_grade_from_netkeiba(race_id: str) -> str | None:
    """等級(grade)が収集ファイルから抽出できないレースについて、結果ページのtitle("菊花賞(G1) 結果・払戻 ...")
    から等級を取得し、.cache/race_grade_cache.jsonへ保存する。1レース1回まで(キャッシュ優先)。
    結果ページは確定後にしか意味が無いが、等級は確定情報(番組上の格付け)のため発走前後で変わらない。
    """
    cache = _load_grade_cache()
    if race_id in cache:
        return cache[race_id]
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from fetch_netkeiba import fetch  # noqa: E402

    html = fetch(f"https://race.netkeiba.com/race/result.html?race_id={race_id}")
    m = re.search(r"<title>([^<]*)</title>", html)
    grade = None
    if m:
        gm = _RESULT_TITLE_GRADE_RE.search(m.group(1))
        grade = gm.group(1).replace("JG", "J.G") if gm else None
    cache[race_id] = grade
    GRADE_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    GRADE_CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    return grade


def sync_from_production(conn: sqlite3.Connection, repo_root: Path, now: datetime, online: bool = False) -> dict:
    races_dir = repo_root / "data" / "races"
    bets = load_jsonl(repo_root / "data" / "stats" / "bets_ledger.jsonl")
    favorites = load_jsonl(repo_root / "data" / "stats" / "favorite_ledger.jsonl")
    feedback_text = _read(repo_root / "methodology" / "feedback_log.md")
    feedback_blocks = parse_feedback_log(feedback_text)

    bets_by_race: dict[str, list[dict]] = {}
    for b in bets:
        bets_by_race.setdefault(b["race_id"], []).append(b)
    favorite_by_race = {f["race_id"]: f for f in favorites}

    synced = 0
    skipped_non_production = 0
    if not races_dir.exists():
        return {"synced": 0, "skipped_non_production": 0}

    for race_dir in sorted(races_dir.iterdir()):
        if not race_dir.is_dir() or "テスト" in race_dir.name:
            continue
        collection_text = _read(race_dir / "collection.md")
        prediction_text = _read(race_dir / "prediction.md")
        if collection_text is None and prediction_text is None:
            continue

        meta = parse_race_meta(collection_text, prediction_text)
        race_id = meta["race_id"]
        # 本番対象の判定: 台帳(bets_ledger.jsonl)に実記録があるレースは常に対象(ground truth)。
        # 台帳に無い場合は、grade抽出がG1〜G3であることを対象条件とする
        # (1勝クラス等の量優先テスト収集・手順テストを排除するため)。
        is_ledgered = bool(race_id) and race_id in bets_by_race
        if not race_id or not (is_ledgered or meta["grade"] in PRODUCTION_GRADES):
            skipped_non_production += 1
            continue
        if meta["grade"] is None and online:
            meta["grade"] = fetch_grade_from_netkeiba(race_id)
        dir_date_m = re.match(r"(\d{4}-\d{2}-\d{2})_(.+)", race_dir.name)
        race_date = dir_date_m.group(1) if dir_date_m else None
        h1_source = prediction_text or collection_text
        h1_line = h1_source.splitlines()[0] if h1_source else None
        # ディレクトリ名(date_レース名)を優先(H1見出しは末尾に副題等が付くことがあるため)。
        race_name = (dir_date_m.group(2) if dir_date_m else None) or parse_race_name(h1_line) or race_dir.name

        post_dt = None
        if race_date and meta["post_time_hhmm"]:
            post_dt = datetime.fromisoformat(f"{race_date}T{meta['post_time_hhmm']}:00")

        race_bets = bets_by_race.get(race_id, [])
        favorite = favorite_by_race.get(race_id)
        settled = bool(race_bets)
        marks = parse_marks(prediction_text)
        buy_text = parse_buy_section(prediction_text)
        feedback = feedback_blocks.get(f"{race_name}|{race_date}", {"finishes": {}, "notes": []})

        timeline = build_timeline_production(
            has_collection=collection_text is not None,
            has_prediction=prediction_text is not None,
            has_buy=buy_text is not None,
            settled=settled,
            post_dt=post_dt,
            now=now,
        )

        conn.execute(
            """INSERT INTO races (race_id, race_date, post_time, basho, race_number, race_name, grade,
                 surface, distance_m, head_count, timeline_json, final_status, source, synced_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'production', ?)
               ON CONFLICT(race_id) DO UPDATE SET
                 race_date=excluded.race_date, post_time=excluded.post_time, basho=excluded.basho,
                 race_number=excluded.race_number, race_name=excluded.race_name, grade=excluded.grade,
                 surface=excluded.surface, distance_m=excluded.distance_m, head_count=excluded.head_count,
                 timeline_json=excluded.timeline_json, final_status=excluded.final_status,
                 source=excluded.source, synced_at=excluded.synced_at""",
            (race_id, race_date, post_dt.isoformat() if post_dt else None, meta["basho"], meta["race_number"],
             race_name, meta["grade"], meta["surface"], meta["distance_m"], meta["head_count"],
             json.dumps(timeline, ensure_ascii=False), "settled" if settled else "pending", now.isoformat()),
        )

        for row in marks:
            conn.execute(
                """INSERT INTO race_entries (race_id, umaban, horse_name, odds, popularity, mark,
                     model_prob, rank_label, source)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'production')""",
                (race_id, row["umaban"], row["horse_name"], row["odds"], row["popularity"], row["mark"],
                 row["model_prob"], row["rank_label"]),
            )

        for b in race_bets:
            conn.execute(
                """INSERT INTO race_bets_and_results (race_id, bet_type, picks_summary, stake, payout, hit,
                     finish_1, finish_2, finish_3, settled, source)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'production')""",
                (race_id, b.get("bet_type"), buy_text, b.get("stake"), b.get("payout"),
                 1 if (b.get("payout") or 0) > (b.get("stake") or 0) else 0,
                 feedback["finishes"].get(1), feedback["finishes"].get(2), feedback["finishes"].get(3)),
            )
        if favorite:
            conn.execute(
                """INSERT INTO race_bets_and_results (race_id, bet_type, picks_summary, stake, payout, hit,
                     finish_1, finish_2, finish_3, settled, source)
                   VALUES (?, 'baseline_favorite_tansho', ?, ?, ?, ?, ?, ?, ?, 1, 'favorite_baseline')""",
                (race_id, f"{favorite.get('favorite_umaban')}番 単勝(1番人気)",
                 favorite.get("stake"), favorite.get("payout"),
                 1 if (favorite.get("payout") or 0) > (favorite.get("stake") or 0) else 0,
                 feedback["finishes"].get(1), feedback["finishes"].get(2), feedback["finishes"].get(3)),
            )
        for note in feedback["notes"]:
            conn.execute(
                "INSERT INTO race_notes (race_id, note_text, source, created_at) VALUES (?, ?, 'feedback_log', ?)",
                (race_id, f"{note['label']}: {note['text']}", now.isoformat()),
            )
        synced += 1

    conn.commit()
    return {"synced": synced, "skipped_non_production": skipped_non_production}


# ── collection_pipeline(未来レース)からの同期 ──

def sync_from_collection_pipeline(conn: sqlite3.Connection, cp_db_path: Path, now: datetime) -> dict:
    if not cp_db_path.exists():
        return {"synced": 0, "reason": "pipeline_state.db not found"}
    cp_conn = sqlite3.connect(str(cp_db_path))
    cp_conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in cp_conn.execute("SELECT * FROM races")]
    cp_conn.close()

    synced = 0
    for row in rows:
        timeline = build_timeline_collection_pipeline(row, now)
        snapshot = _load_shutuba_cache(row["race_id"])
        race_name = snapshot.get("race_name") if snapshot else None
        conn.execute(
            """INSERT INTO races (race_id, race_date, post_time, basho, race_number, race_name, grade,
                 surface, distance_m, head_count, timeline_json, final_status, source, synced_at)
               VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, 'pending', 'collection_pipeline', ?)
               ON CONFLICT(race_id) DO UPDATE SET
                 timeline_json=excluded.timeline_json, race_name=COALESCE(excluded.race_name, races.race_name),
                 synced_at=excluded.synced_at""",
            (row["race_id"], row["race_date"], row["post_time"], row["basho"], race_name, row["grade"],
             row.get("surface"), row.get("distance_m"), snapshot.get("head_count") if snapshot else None,
             json.dumps(timeline, ensure_ascii=False), now.isoformat()),
        )
        if snapshot:
            for h in snapshot.get("horses", []):
                conn.execute(
                    """INSERT INTO race_entries (race_id, umaban, waku, horse_name, horse_id, jockey_name,
                         trainer_name, odds, popularity, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'collection_pipeline')""",
                    (row["race_id"], h.get("umaban"), h.get("draw"), h.get("horse_name"), h.get("horse_id"),
                     h.get("jockey_name"), h.get("trainer_name"), h.get("odds"), h.get("popularity")),
                )
        synced += 1
    conn.commit()
    return {"synced": synced}


def _load_shutuba_cache(race_id: str) -> dict | None:
    path = SHUTUBA_CACHE_DIR / f"{race_id}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def fetch_and_cache_shutuba(race_id: str, post_time: datetime | None, now: datetime) -> dict | None:
    """未来レースのshutuba.htmlを実フェッチし、.cache/race_db_shutuba/{race_id}.jsonへ保存する。
    既にキャッシュがあれば再フェッチしない(単一レース1回まで)。ネットワーク利用はこの関数のみ。

    リーク防止(leak-reviewer指摘、2026-12-01修正): post_time判明済みで既に発走後(now>=post_time)の
    レースはフェッチしない(発走後の出馬表はオッズ等が確定値に変わり、発走前スナップショットとして
    扱えないため)。fetched_atをキャッシュに記録し、fetched_at<post_timeをここでも検証する
    (collection_pipeline.db.record_fetch_auditと同じ方針)。
    """
    cached = _load_shutuba_cache(race_id)
    if cached is not None:
        return cached
    if post_time is None:
        # leak-reviewer指摘(2026-12-01): 発走時刻が不明だと発走後判定もfetched_at<post_time監査も
        # 効かなくなるため、post_time不明のレースは安全側でフェッチしない。
        print(f"[race_db] race_id={race_id} はpost_time不明のためshutuba.htmlを取得しない(安全側)", file=sys.stderr)
        return None
    if now >= post_time:
        print(f"[race_db] race_id={race_id} は発走済みのためshutuba.htmlを取得しない(リーク防止)", file=sys.stderr)
        return None
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    sys.path.insert(0, str(ML_ROOT / "collection_pipeline"))
    from fetch_netkeiba import fetch  # noqa: E402
    import shutuba_parser  # noqa: E402

    fetched_at = cp_config.now_jst()
    snapshot = shutuba_parser.fetch_shutuba_snapshot(race_id, fetch)
    assert post_time is None or fetched_at < post_time, (
        f"リーク検出: race_id={race_id} の取得時刻({fetched_at})が発走時刻({post_time})以降"
    )
    snapshot["fetched_at"] = fetched_at.isoformat()
    SHUTUBA_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    (SHUTUBA_CACHE_DIR / f"{race_id}.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return snapshot


def sync_all(
    conn: sqlite3.Connection, repo_root: Path = REPO_ROOT,
    cp_db_path: Path | None = None, now: datetime | None = None, fetch_future_shutuba: bool = False,
) -> dict:
    # JST統一(leak-reviewer指摘、2026-12-01修正): post_timeはnetkeiba由来のJST naive値のため、
    # 比較する「現在時刻」もJSTに揃える(collection_pipeline/config.now_jstと同じ理由、
    # UTC実行環境でdatetime.now()を使うと9時間ずれ、発走済み判定・リークガードが狂う)。
    now = now or cp_config.now_jst()
    cp_db_path = cp_db_path or (ML_ROOT / ".cache" / "collection" / "pipeline_state.db")
    reset_tables(conn)

    if fetch_future_shutuba and cp_db_path.exists():
        cp_conn = sqlite3.connect(str(cp_db_path))
        cp_conn.row_factory = sqlite3.Row
        pending = [(r["race_id"], r["post_time"]) for r in cp_conn.execute("SELECT race_id, post_time FROM races")]
        cp_conn.close()
        for rid, post_time_str in pending:
            try:
                post_dt = datetime.fromisoformat(post_time_str) if post_time_str else None
                fetch_and_cache_shutuba(rid, post_dt, now)
            except Exception as exc:  # noqa: BLE001 (ネットワーク系は失敗しても他レースを続行)
                print(f"[race_db] shutuba取得失敗 race_id={rid}: {exc}", file=sys.stderr)

    prod_summary = sync_from_production(conn, repo_root, now, online=fetch_future_shutuba)
    cp_summary = sync_from_collection_pipeline(conn, cp_db_path, now)
    return {"production": prod_summary, "collection_pipeline": cp_summary}


def fetch_all_races(conn: sqlite3.Connection) -> list[dict]:
    rows = [dict(r) for r in conn.execute("SELECT * FROM races ORDER BY post_time")]
    for r in rows:
        r["timeline"] = json.loads(r.pop("timeline_json") or "[]")
        r["entries"] = [dict(e) for e in conn.execute(
            "SELECT * FROM race_entries WHERE race_id=? ORDER BY umaban", (r["race_id"],)
        )]
        r["bets_and_results"] = [dict(b) for b in conn.execute(
            "SELECT * FROM race_bets_and_results WHERE race_id=?", (r["race_id"],)
        )]
        r["notes"] = [dict(n) for n in conn.execute(
            "SELECT * FROM race_notes WHERE race_id=?", (r["race_id"],)
        )]
    return rows


def _cli() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="race_db CLI")
    parser.add_argument("command", choices=["sync", "show", "list"])
    parser.add_argument("race_id", nargs="?")
    parser.add_argument("--online", action="store_true", help="未来レースのshutuba.htmlを実フェッチする")
    args = parser.parse_args()

    conn = connect()
    if args.command == "sync":
        summary = sync_all(conn, fetch_future_shutuba=args.online)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    elif args.command == "list":
        for r in fetch_all_races(conn):
            print(r["race_id"], r["race_date"], r["race_name"], r["grade"], r["source"])
    elif args.command == "show":
        rows = [r for r in fetch_all_races(conn) if r["race_id"] == args.race_id]
        print(json.dumps(rows[0] if rows else None, ensure_ascii=False, indent=2, default=str))
    conn.close()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        _cli()
        sys.exit(0)

    # ── 自己テスト(ネットワーク不使用、固定fixtureのみ) ──
    import tempfile

    collection_fixture = (
        "# テスト特別 collection.md\n\n"
        "race_id: 202605050999（G3、東京11R、ダ1600m・左、良、3頭、発走15:30 JST）\n"
    )
    prediction_fixture = (
        "# テスト特別2026 prediction.md\n\n"
        "race_id: 202605050999（G3、東京11R、ダ1600m・左、良、3頭、発走15:30 JST）\n\n"
        "## 印・勝率見込み・買い目\n\n"
        "| 印 | 馬番 | 馬名 | 人気 | オッズ | 勝率見込み | 使った型 |\n"
        "|---|---|---|---|---|---|---|\n"
        "| ◎ | 1 | テストホースA | 1人気 | 2.5倍 | 30% | 型1 |\n"
        "| ○ | 2 | テストホースB | 2人気 | 4.0倍 | 20% | 型2 |\n"
        "| △ | 3 | テストホースC | 3人気 | 9.0倍 | - | 型4 |\n\n"
        "## 買い目\n"
        "**◎単勝のみ、1番テストホースA 5,000円全額。**\n"
    )
    feedback_fixture = (
        "## ログ\n\n"
        "### 検証用G3（2026-11-20）\n"
        "- 予想: ◎1番テストホースA\n"
        "- 結果: 1着1番テストホースA（◎、1人気）／2着2番テストホースB（○）／3着3番テストホースC（△）。\n"
        "- 的中/不的中: ◎的中。\n"
        "- 当たった読み: 型1の評価がそのまま的中した。\n"
        "- 外れた読み: 特になし。\n"
    )

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        race_dir = root / "data" / "races" / "2026-11-20_テスト特別"
        race_dir.mkdir(parents=True)
        (race_dir / "collection.md").write_text(collection_fixture, encoding="utf-8")
        (race_dir / "prediction.md").write_text(prediction_fixture, encoding="utf-8")
        (root / "methodology").mkdir()
        (root / "methodology" / "feedback_log.md").write_text(feedback_fixture, encoding="utf-8")
        stats_dir = root / "data" / "stats"
        stats_dir.mkdir()
        (stats_dir / "bets_ledger.jsonl").write_text(
            json.dumps({"race_id": "202605050999", "race_name": "テスト特別", "date": "2026-11-20",
                        "stake": 5000, "payout": 12500, "predicted_prob": 30,
                        "bet_type": "単勝(1番テストホースA)"}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        (stats_dir / "favorite_ledger.jsonl").write_text(
            json.dumps({"race_id": "202605050999", "race_name": "テスト特別", "date": "2026-11-20",
                        "stake": 5000, "payout": 12500, "favorite_umaban": "1", "favorite_odds": 2.5},
                       ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        # NOTE: race_dir(ディレクトリ名に「テスト」を含む)はsync_from_productionでは除外対象
        # のため、ここではsync_from_productionを経由せず、パース関数(parse_race_meta等)を
        # 直接呼んで検証する(sync_from_production自体の除外動作は後段のrace_dir2で別途検証する)。
        meta = parse_race_meta(collection_fixture, prediction_fixture)
        assert meta["race_id"] == "202605050999", meta
        assert meta["grade"] == "G3", meta
        assert meta["post_time_hhmm"] == "15:30", meta
        assert meta["surface"] == "dirt" and meta["distance_m"] == 1600, meta
        assert meta["basho"] == "東京" and meta["race_number"] == "11", meta
        print("parse_race_meta: race_id/grade/post_time/surface/distance/basho/R を正しく抽出")

        marks = parse_marks(prediction_fixture)
        assert len(marks) == 3, marks
        assert marks[0] == {
            "mark": "◎", "umaban": 1, "horse_name": "テストホースA", "popularity": 1,
            "odds": 2.5, "model_prob": 0.30, "rank_label": "S",
        }, marks[0]
        assert marks[2]["model_prob"] is None, marks[2]  # "-"は未確定(ダミー値で埋めない)
        print("parse_marks: 印・馬番・馬名・人気・オッズ・勝率見込みを正しく抽出(勝率見込み'-'はNone)")

        buy = parse_buy_section(prediction_fixture)
        assert buy and "テストホースA" in buy, buy
        print("parse_buy_section: 買い目セクションを抽出")

        fb = parse_feedback_log(feedback_fixture)
        key = "検証用G3|2026-11-20"
        assert key in fb, fb
        assert fb[key]["finishes"] == {1: "1番テストホースA", 2: "2番テストホースB", 3: "3番テストホースC"}, fb[key]
        assert any(n["label"] == "当たった読み" for n in fb[key]["notes"]), fb[key]
        print("parse_feedback_log: 1〜3着・当たった読み/外れた読みを抽出")

        assert rank_label(0.30) == "S" and rank_label(0.20) == "A" and rank_label(0.10) == "C"
        assert rank_label(0.01) == "D" and rank_label(None) is None
        print("rank_label: S/A/B/C/D閾値を確認")

        # production同期の統合テスト(ディレクトリ名から「テスト」を除いた別名で再配置)
        race_dir2 = root / "data" / "races" / "2026-11-20_検証用G3"
        race_dir2.mkdir(parents=True)
        (race_dir2 / "collection.md").write_text(collection_fixture, encoding="utf-8")
        (race_dir2 / "prediction.md").write_text(prediction_fixture, encoding="utf-8")
        # 非対象(グレード無し)レースも1件混ぜ、スキップされることを確認
        race_dir3 = root / "data" / "races" / "2026-11-20_1勝クラス"
        race_dir3.mkdir(parents=True)
        (race_dir3 / "collection.md").write_text("# 1勝クラス collection.md\n\nrace_id 202605050998\n発走14:00\n",
                                                    encoding="utf-8")

        db_path = root / "race_db_test.sqlite3"
        conn = connect(db_path)
        summary = sync_from_production(conn, root, now=datetime(2026, 11, 21, 0, 0))
        assert summary["synced"] == 1, summary  # race_dir(テスト含む)は除外、race_dir2のみ対象
        assert summary["skipped_non_production"] == 1, summary
        races = fetch_all_races(conn)
        assert len(races) == 1 and races[0]["race_id"] == "202605050999", races
        assert races[0]["source"] == "production" and races[0]["final_status"] == "settled"
        timeline_by_step = {s["step"]: s for s in races[0]["timeline"]}
        assert timeline_by_step["scouting"]["status"] == "done"
        assert timeline_by_step["feature_training"]["status"] == "done"
        assert timeline_by_step["settlement"]["status"] == "done"
        bets = races[0]["bets_and_results"]
        assert any(b["source"] == "production" and b["hit"] == 1 for b in bets), bets
        assert any(b["source"] == "favorite_baseline" for b in bets), bets
        assert any(b["finish_1"] == "1番テストホースA" for b in bets), bets
        assert len(races[0]["notes"]) == 2, races[0]["notes"]
        print("sync_from_production: 本番ディレクトリ名フィルタ・非対象グレード除外・"
              "台帳突合・feedback_log突合・タイムライン判定を確認")
        conn.close()

    # ── build_timeline_collection_pipeline: 発走前/発走後の分岐(leak-reviewer指摘によるカバレッジ追加) ──
    cp_row = {"post_time": "2026-12-06T15:40:00", "grade": "G1", "phase1_status": "pending", "phase2_status": "pending"}
    before = build_timeline_collection_pipeline(cp_row, now=datetime(2026, 12, 1, 0, 0))
    after = build_timeline_collection_pipeline(cp_row, now=datetime(2026, 12, 6, 16, 0))
    before_by_step = {s["step"]: s for s in before}
    after_by_step = {s["step"]: s for s in after}
    assert before_by_step["post"]["status"] != "done", before_by_step["post"]
    assert after_by_step["post"]["status"] == "done", after_by_step["post"]
    assert before_by_step["scouting"]["scheduled_at"] is not None, before_by_step["scouting"]
    print("build_timeline_collection_pipeline: 発走前はpost未完了・発走後はpost完了になることを確認")

    # ── fetch_and_cache_shutuba: 発走済みレースはネットワーク到達前にNoneで中断する(リーク防止) ──
    stale_result = fetch_and_cache_shutuba(
        "000000000000", post_time=datetime(2026, 12, 6, 15, 40), now=datetime(2026, 12, 6, 16, 0)
    )
    assert stale_result is None, stale_result
    print("fetch_and_cache_shutuba: 発走済み(now>=post_time)はフェッチせずNoneを返すことを確認(リーク防止)")

    unknown_post_result = fetch_and_cache_shutuba("000000000001", post_time=None, now=datetime(2026, 12, 6, 16, 0))
    assert unknown_post_result is None, unknown_post_result
    print("fetch_and_cache_shutuba: post_time不明は発走後判定ができないため安全側でフェッチしないことを確認")

    print("race_db.py 自己テストすべてOK")
