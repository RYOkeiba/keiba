#!/usr/bin/env python3
"""discovery: race.netkeiba.com の開催日レース一覧から、未来の対象レース(JRA平地G1〜G3)を発見しDBへ登録する。

実HTML検証(2026-11-30、Subagentで取得・保存: .cache/_racelist_race_20261206.html):
- 一覧本体は `https://race.netkeiba.com/top/race_list_sub.html?kaisai_date=YYYYMMDD`
  (race_list.htmlは空の殻でJSが本体を読み込む)。出走登録が公開されたレースだけが載る
  (2026-12-06時点ではG1の1件のみ)。当て推量のrace_id生成は行わず、掲載された行だけを登録する。
- 1レース=`<li class="RaceList_DataItem">`。race_id=`shutuba.html?race_id=(\\d{12})`、
  発走時刻=`RaceList_Itemtime">HH:MM`、グレード=`Icon_GradeType(\\d+)`(アイコン番号のみ。
  1=G1は実HTMLで確認済み。2=G2・3=G3は命名規則に基づく推定で未検証。それ以外の番号は
  None=対象外として扱う(安全側: 誤って対象に入れない))。
- 開催場はrace_idの5-6桁目(01〜10=JRA。それ以外=地方は除外)。
リーク対策: 発走時刻が現在以前のレースは登録しない(発走済みレースへの事後予想を作らない)。
"""
from __future__ import annotations

import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import db  # noqa: E402

LIST_URL = "https://race.netkeiba.com/top/race_list_sub.html?kaisai_date={ymd}"
BASHO_NAMES = {"01": "札幌", "02": "函館", "03": "福島", "04": "新潟", "05": "東京",
               "06": "中山", "07": "中京", "08": "京都", "09": "阪神", "10": "小倉"}
GRADE_BY_ICON = {1: "G1", 2: "G2", 3: "G3"}
LOOKAHEAD_DAYS = 7
MIN_INTERVAL_HOURS = 6  # 5分cronの度に一覧を叩かない(netkeibaへの負荷抑制)

_ITEM_SPLIT = re.compile(r'<li class="RaceList_DataItem')
_RACE_ID = re.compile(r"race_id=(\d{12})")
_TIME = re.compile(r'RaceList_Itemtime">\s*(\d{1,2}):(\d{2})')
_GRADE = re.compile(r"Icon_GradeType(\d+)\b")
_DIST = re.compile(r'RaceList_ItemLong\s+(Dart|Turf)[^>]*>[^\d]*(\d+)m')


def parse_race_list(html: str, ymd: str) -> list[dict]:
    """一覧HTMLからJRAのレース行を抽出する。地方(場所コード01〜10以外)は除外。"""
    out = []
    for chunk in _ITEM_SPLIT.split(html)[1:]:
        m_id = _RACE_ID.search(chunk)
        m_t = _TIME.search(chunk)
        if not m_id or not m_t:
            continue
        race_id = m_id.group(1)
        if race_id[4:6] not in BASHO_NAMES or not race_id.startswith(ymd[:4]):
            continue
        g = _GRADE.search(chunk)
        d = _DIST.search(chunk)
        out.append({
            "race_id": race_id,
            "race_date": f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}",
            "post_time": datetime(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:]),
                                  int(m_t.group(1)), int(m_t.group(2))).isoformat(),
            "grade": GRADE_BY_ICON.get(int(g.group(1))) if g else None,
            "basho": BASHO_NAMES[race_id[4:6]],
            "surface": ("ダート" if d.group(1) == "Dart" else "芝") if d else None,
            "distance_m": int(d.group(2)) if d else None,
        })
    return out


def discover(conn, now: datetime, fetch_fn: Callable[[str], str],
             lookahead_days: int = LOOKAHEAD_DAYS, force: bool = False) -> dict:
    """今日〜lookahead_days日後の一覧を取得し、未来の対象レースをDBへ登録する(冪等)。"""
    last = db.get_meta(conn, "last_discovery_at")
    if not force and last and now - datetime.fromisoformat(last) < timedelta(hours=MIN_INTERVAL_HOURS):
        return {"ran": False, "registered": [], "ignored_past": [], "ignored_nontarget": [], "errors": []}
    summary = {"ran": True, "registered": [], "ignored_past": [], "ignored_nontarget": [], "errors": []}
    for i in range(lookahead_days + 1):
        ymd = (now.date() + timedelta(days=i)).strftime("%Y%m%d")
        try:
            races = parse_race_list(fetch_fn(LIST_URL.format(ymd=ymd)), ymd)
        except Exception as e:  # noqa: BLE001 — 1日分の失敗で全体を止めない
            summary["errors"].append((ymd, str(e)))
            continue
        for r in races:
            if datetime.fromisoformat(r["post_time"]) <= now:
                summary["ignored_past"].append(r["race_id"])
            elif not config.is_target_race(r["grade"]):
                summary["ignored_nontarget"].append(r["race_id"])
            else:
                db.upsert_race(conn, r["race_id"], r["race_date"], post_time=r["post_time"],
                               grade=r["grade"], basho=r["basho"], surface=r["surface"],
                               distance_m=r["distance_m"])
                summary["registered"].append(r["race_id"])
    if not summary["errors"]:
        db.set_meta(conn, "last_discovery_at", now.isoformat())
    return summary


if __name__ == "__main__":
    import tempfile

    html = (Path(__file__).resolve().parent / "fixtures" / "_racelist_race_20261206.html").read_text(
        encoding="utf-8", errors="ignore")
    rows = parse_race_list(html, "20261206")
    # 固定fixture(collection_pipeline/fixtures/、2026-12-01取得)の掲載件数。掲載件数は時点で変わるため
    # 対象G1レースの行は race_id で特定して検証する
    assert len(rows) == 10, rows
    r = {x["race_id"]: x for x in rows}["202607040211"]
    assert (r["race_id"], r["grade"], r["post_time"], r["basho"], r["distance_m"], r["surface"]) == (
        "202607040211", "G1", "2026-12-06T15:40:00", "中京", 1800, "ダート"), r
    print(f"parse_race_list: 実HTMLから {r['race_id']} {r['grade']} {r['post_time']} {r['basho']} を抽出")

    # 合成: 地方(場所コード30)・未勝利(アイコン無)・G2・発走済みを混ぜて絞り込みを検証
    def item(rid, t, icon):
        ic = f'<span class="Icon_GradeType Icon_GradeType{icon} Icon_GradePos01"></span>' if icon else ""
        return (f'<li class="RaceList_DataItem"><a href="../race/shutuba.html?race_id={rid}&rf=x">'
                f'{ic}<span class="RaceList_Itemtime">{t} </span>'
                f'<span class="RaceList_ItemLong Turf">芝2000m</span></a></li>')
    synth = "".join([item("202630040211", "15:40", 1), item("202607040201", "10:05", None),
                     item("202607040210", "15:00", 2), item("202607040211", "15:40", 1),
                     item("202607040209", "09:00", 3), item("202607040208", "12:00", 15)])
    now = datetime(2026, 12, 6, 9, 30)
    with tempfile.TemporaryDirectory() as tmp:
        conn = db.connect(Path(tmp) / "d.db")
        s = discover(conn, now, lambda url: synth if "20261206" in url else "", lookahead_days=1)
        assert s["registered"] == ["202607040210", "202607040211"], s
        assert s["ignored_past"] == ["202607040209"], s       # 09:00は9:30時点で発走済み
        assert s["ignored_nontarget"] == ["202607040201", "202607040208"], s  # 無印・Listed相当
        assert "202630040211" not in str(s), "地方は除外されるはず"
        print(f"discover: 登録={s['registered']} 発走済み無視={s['ignored_past']} 対象外無視={s['ignored_nontarget']}")
        # 冪等・間隔制限: 直後の再実行は走らない。force/6時間後は走り、既存フェーズ状態を壊さない
        db.mark_phase_status(conn, "202607040211", "phase1", "done")
        assert discover(conn, now + timedelta(minutes=5), lambda u: synth)["ran"] is False
        s2 = discover(conn, now + timedelta(hours=7), lambda u: synth if "20261206" in u else "", lookahead_days=1)
        row = [x for x in db.get_active_races(conn) if x["race_id"] == "202607040211"][0]
        assert s2["ran"] and row["phase1_status"] == "done" and row["grade"] == "G1", row
        assert len(db.get_active_races(conn)) == 2
        print("discover: 6時間の間隔制限・再実行の冪等性・既存フェーズ状態の保持を確認")
        # 取得失敗は握りつぶして継続、失敗時は last_discovery_at を更新しない(次回すぐ再試行)
        def boom(u):
            raise RuntimeError("net down")
        s3 = discover(conn, now + timedelta(hours=20), boom, lookahead_days=1)
        assert s3["errors"] and db.get_meta(conn, "last_discovery_at") != (now + timedelta(hours=20)).isoformat()
        print("discover: 取得失敗でもクラッシュせず、次回再試行されることを確認")
        conn.close()
    # 回帰テスト(2026-11-30監査指摘): 実行環境のTZ(ActionsはUTC)に依らず、now_jst()は常にJST
    from datetime import timezone
    utc_plus9 = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=9)
    assert abs((config.now_jst() - utc_plus9).total_seconds()) < 5, (config.now_jst(), utc_plus9)
    print("config.now_jst(): UTC+9(JST)であることを確認(runnerがUTCでも発走時刻と比較可能)")
    print("collection_pipeline/discovery.py 自己テストすべてOK")
