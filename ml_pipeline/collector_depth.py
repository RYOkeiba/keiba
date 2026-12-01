#!/usr/bin/env python3
"""collector_depth: 収集深度(Lv.1〜3)に応じた収集項目の計画と、属性の計算(PDCA#16)。

- 深度→項目の対応は PDCA_LOG.md「PDCA#16 事前登録」/ AI_HANDOVER「内部アーキテクチャ仕様」の正本どおり。
- **調教評価はデータ源が無いため未実装**と明示する(実装済みと偽らない)。
- 計画(plan_for_race)は条件キーの深度台帳(race_db.depth_ledger)から決まり、深度が上がれば自動で項目が増える。
- 属性の計算(compute_attributes)は race_attributes の as-of 純関数だけを使い、収集先(DB・スナップショット)の読み書きはしない。
使い方: python3 collector_depth.py --selftest
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import race_attributes as ra  # noqa: E402
import postmortem_analyzer as pm  # noqa: E402
import race_db  # noqa: E402

ATTRS = [
    {"id": "lap_context", "label": "ラップ(ペース文脈)", "level": 2, "status": "implemented", "source": "過去レースの確定結果(勝ち馬のタイム・上がり3F)"},
    {"id": "day_bias_fb", "label": "当日馬場バイアス(前後)", "level": 2, "status": "implemented", "source": "同日・同場・同馬場の先行レースの確定結果"},
    {"id": "jockey_place", "label": "騎手コース別2〜3着率", "level": 2, "status": "implemented", "source": "過去の騎手×コース成績"},
    {"id": "odds_timeseries", "label": "時系列オッズ(15分前まで)", "level": 2, "status": "implemented", "source": "Phase3a/3cのスナップショット(収集のみ・過去データなし)"},
    {"id": "day_bias_io", "label": "内外トラックバイアス", "level": 3, "status": "implemented", "source": "同日の先行レースの3着内の枠番"},
    {"id": "sanrentan_synth", "label": "三連単2着付け合成オッズ監視", "level": 3, "status": "implemented", "source": "確定前オッズからのHarville合成(#14、評価は保留)"},
    {"id": "training", "label": "調教評価", "level": 3, "status": "unimplemented", "source": "データ源なし(未実装)"},
]
BASE = {"id": "standard", "label": "標準(出馬表・オッズ・馬体重)", "level": 1, "status": "implemented", "source": "Phase1〜3の出馬表スナップショット"}


def plan_for_depth(level: int) -> list[dict]:
    """深度level(1〜3)で収集する項目(標準+level以下の拡張)。"""
    assert level in (1, 2, 3), level
    return [BASE] + [a for a in ATTRS if a["level"] <= level]


def plan_for_race(conn, race_id: str) -> dict:
    """出走予定・確定レースの収集計画。深度は条件キーの台帳の現在値(自動切替)。"""
    r = dict(conn.execute("SELECT * FROM races WHERE race_id=?", (race_id,)).fetchone())
    key = pm.condition_key(r)
    depth = race_db.get_depth(conn, key)
    items = plan_for_depth(depth)
    return {"race_id": race_id, "key": key, "depth": depth, "items": items,
            "n_implemented": sum(1 for i in items if i["status"] == "implemented"), "n_unimplemented": sum(1 for i in items if i["status"] != "implemented")}


def apply_plans(conn) -> int:
    """出走予定レースの収集計画をレースメモ(kind=collection)に記録する(同じ内容は重複しない)。"""
    n = 0
    for r in conn.execute("SELECT race_id FROM races WHERE status='upcoming'").fetchall():
        p = plan_for_race(conn, r["race_id"])
        body = f"収集計画 Depth Lv.{p['depth']}({p['key']}): " + "、".join(f"{i['label']}{'' if i['status'] == 'implemented' else '(未実装)'}" for i in p["items"])
        race_db.add_note(conn, r["race_id"], "collection", body)
        n += 1
    conn.commit()
    return n


def compute_attributes(depth: int, race: dict, entries: list[dict], hist: ra.History, earlier_today: list[dict] | None = None,
                       snaps: dict | None = None, post_time: str | None = None) -> dict:
    """深度に応じた属性を計算する。entries: [{'umaban','horse_id','jockey_id'}]。未取得は理由付きでNone。
    as-ofの基準日は race['race_date']。earlier_today は呼び出し側が race_no<対象 のレースだけを渡す。"""
    ids = {a["id"] for a in plan_for_depth(depth)}
    out: dict = {"depth": depth, "horses": {e["umaban"]: {} for e in entries}, "race": {}}
    d = race["race_date"]
    if "lap_context" in ids:
        for e in entries:
            out["horses"][e["umaban"]].update(ra.horse_pace_history(hist, e["horse_id"], d))
    if "jockey_place" in ids:
        ck = ra.course_key(race)
        for e in entries:
            out["horses"][e["umaban"]]["jockey_place"] = ra.jockey_place_rates(hist, e["jockey_id"], ck, d)
    if "day_bias_fb" in ids or "day_bias_io" in ids:
        b = ra.day_bias(earlier_today or [])
        if "day_bias_fb" in ids:
            out["race"]["bias_front_back"] = b["front_back"]
        if "day_bias_io" in ids:
            out["race"]["bias_inside_outside"] = b["inside_outside"]
        out["race"]["bias_samples"] = {"n_races": b["n_races"], "n_samples": b["n_samples"]}
    if "odds_timeseries" in ids:
        dr = ra.odds_drift(snaps or {}, post_time) if post_time else {}
        for u, v in dr.items():
            out["horses"][u]["odds_drift"] = v
        out["race"]["odds_timeseries"] = "取得済み" if dr else "未取得(3a・3cが発走前に揃っていない)"
    return out


def selftest() -> None:
    assert [i["id"] for i in plan_for_depth(1)] == ["standard"]
    p2 = [i["id"] for i in plan_for_depth(2)]
    assert p2 == ["standard", "lap_context", "day_bias_fb", "jockey_place", "odds_timeseries"], p2
    p3 = plan_for_depth(3)
    assert [i["id"] for i in p3][-3:] == ["day_bias_io", "sanrentan_synth", "training"] and len(p3) == 8
    assert [i["id"] for i in p3 if i["status"] != "implemented"] == ["training"], "調教評価は未実装と明示"
    # 計画は深度台帳に従って自動で切り替わる
    conn = race_db.connect(":memory:")
    race_db.upsert_race(conn, {"race_id": "F1", "race_date": "2026-12-06", "post_time": "2026-12-06T15:40:00", "basho": "中京", "race_no": 11,
                               "race_name": "x", "grade": "G1", "surface": "dirt", "distance_m": 1800, "status": "upcoming", "source": "collection"})
    p = plan_for_race(conn, "F1")
    assert p["depth"] == 1 and p["n_implemented"] == 1 and p["key"] == "ダ-1401-1800-重賞"
    race_db.set_depth(conn, p["key"], 2, "テスト")
    assert plan_for_race(conn, "F1")["depth"] == 2 and plan_for_race(conn, "F1")["n_implemented"] == 5
    race_db.set_depth(conn, p["key"], 3, "テスト")
    assert plan_for_race(conn, "F1")["n_unimplemented"] == 1
    assert apply_plans(conn) == 1 and apply_plans(conn) == 1
    notes = conn.execute("SELECT body FROM race_notes WHERE race_id='F1' AND kind='collection'").fetchall()
    assert len(notes) == 1 and "調教評価(未実装)" in notes[0]["body"], "同じ計画は重複記録されず、未実装が明記される"
    # 属性の計算: 深度で項目が増える
    races = {"r1": {"race_date": "2024-01-01", "distance_m": 1600, "surface": "turf", "horses": [
        {"horse_id": "H", "jockey_id": "J", "finish_position": 1, "finish_time_sec": 96.0, "last_3f_sec": 37.5}, {"horse_id": "G", "jockey_id": "K", "finish_position": 2, "finish_time_sec": 96.3, "last_3f_sec": 36.0}]}}
    hist = ra.History(races)
    race = {"race_date": "2024-06-01", "distance_m": 1600, "surface": "turf"}
    es = [{"umaban": 1, "horse_id": "H", "jockey_id": "J"}]
    a1 = compute_attributes(1, race, es, hist)
    assert a1["horses"][1] == {} and a1["race"] == {}, "Lv.1は標準のみ(拡張属性なし)"
    a2 = compute_attributes(2, race, es, hist, post_time="2024-06-01T15:00:00")
    assert a2["horses"][1]["last_pace_class"] == "前傾(ハイ)" and a2["horses"][1]["jockey_place"] is None and "bias_front_back" in a2["race"] and "bias_inside_outside" not in a2["race"]
    assert a2["race"]["odds_timeseries"].startswith("未取得")
    a3 = compute_attributes(3, race, es, hist, post_time="2024-06-01T15:00:00")
    assert "bias_inside_outside" in a3["race"], "Lv.3で内外バイアスが加わる"
    print("collector_depth.py 自己テストOK(深度別の収集計画・台帳に従う自動切替・未実装の明示・属性計算の深度依存)")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--apply" in sys.argv:  # 出走予定レースの収集計画をDBのレースメモに記録
        c = race_db.connect()
        print({"plans_applied": apply_plans(c)})
