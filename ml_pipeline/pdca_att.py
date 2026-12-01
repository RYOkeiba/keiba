#!/usr/bin/env python3
"""pdca_att: 馬ごとの#16属性(as-of)を作る共有部品(PDCA#19)。run_pdca18.pyの属性ロジックと同じ定義(既存ファイルは変更せず、新規に切り出し)。

att_of(row) は、行(race_id, horse_id, race_date, last_running_style)について、対象日より厳密に前の情報だけから
  l3rank(直近3走の上がり3F順位平均)・last_pace_num(直前走のペース区分: 前傾+1/平均0/後傾-1)・silver_gap(騎手のコース別2〜3着率−勝率)・
  bias(同日・同場・同馬場でrace_noが小さい先行レースの前後バイアス: 前+1/後-1/なし0)・front_flag(先行型1/他0/不明None)を返す。
使い方: python3 pdca_att.py --selftest
"""
from __future__ import annotations

import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))
import race_attributes as ra  # noqa: E402

LAST_PACE_NUM = {"前傾(ハイ)": 1.0, "平均": 0.0, "後傾(スロー)": -1.0}
ATT_COLS = ["att_l3rank", "att_lastpace", "att_silver_gap", "att_bias_x_front"]


def make_att_fn(races: dict):
    hist = ra.History(races)
    day_idx: dict[tuple, list[tuple[int, dict]]] = defaultdict(list)
    for rid, r in races.items():
        day_idx[(r.get("race_date"), r.get("basho"), r.get("surface"))].append((int(rid[-2:]), r))
    jockey_of = {(rid, h["horse_id"]): h.get("jockey_id") for rid, r in races.items() for h in r.get("horses", []) if h.get("horse_id")}
    bias_cache: dict[str, int] = {}
    att_cache: dict[tuple, dict] = {}

    def bias_of(rid: str) -> int:
        if rid not in bias_cache:
            r = races[rid]
            earlier = [x for no, x in day_idx[(r.get("race_date"), r.get("basho"), r.get("surface"))] if no < int(rid[-2:])]
            fb = ra.day_bias(earlier)["front_back"]
            bias_cache[rid] = 1 if fb == "前" else -1 if fb == "後" else 0
        return bias_cache[rid]

    def att_of(row: dict) -> dict:
        key = (row["race_id"], row["horse_id"])
        if key not in att_cache:
            rid, d = row["race_id"], row["race_date"]
            hp = ra.horse_pace_history(hist, row["horse_id"], d)
            jid = jockey_of.get(key)
            jr = ra.jockey_place_rates(hist, jid, ra.course_key(races[rid]), d) if jid else None
            st = row.get("last_running_style")
            att_cache[key] = {"l3rank": hp["avg_l3_rank_last3"], "last_pace_num": LAST_PACE_NUM.get(hp["last_pace_class"]),
                              "silver_gap": jr["silver_gap"] if jr else None, "bias": bias_of(rid),
                              "front_flag": None if st is None else (1.0 if st in (0, 1) else 0.0), "last_pace_class": hp["last_pace_class"]}
        return att_cache[key]
    return att_of


def att_row(row: dict, att: dict) -> dict:
    """行にE0の4属性を付ける(欠損はNoneのまま)。"""
    front, bias = att.get("front_flag"), att.get("bias")
    r = dict(row)
    r["att_l3rank"] = att.get("l3rank")
    r["att_lastpace"] = att.get("last_pace_num")
    r["att_silver_gap"] = att.get("silver_gap")
    r["att_bias_x_front"] = None if front is None or bias is None else bias * front
    return r


def selftest() -> None:
    def race(rid, date, no, l3a, l3b):
        return {"race_date": date, "basho": "東京", "surface": "turf", "distance_m": 1600, "head_count": 2, "horses": [
            {"horse_id": "H", "jockey_id": "J", "finish_position": 1, "finish_time_sec": 96.0, "last_3f_sec": l3a, "passage": "1-1", "draw": 1},
            {"horse_id": "G", "jockey_id": "K", "finish_position": 2, "finish_time_sec": 96.3, "last_3f_sec": l3b, "passage": "2-2", "draw": 2}]}
    base = {"202501010101": race("202501010101", "2025-01-05", 1, 37.5, 36.0), "202501010201": race("202501010201", "2025-02-05", 1, 36.0, 36.5),
            "202501010301": race("202501010301", "2025-03-05", 1, 36.4, 36.0)}
    row = {"race_id": "202501010301", "horse_id": "H", "race_date": "2025-03-05", "last_running_style": 0}
    a = make_att_fn(base)(row)
    assert a["l3rank"] == (2 + 1) / 2 and a["last_pace_num"] == 0.0 and a["front_flag"] == 1.0, a  # 対象日(3/5)より前の2走のみ
    # as-of不変性: 対象日以降のレース結果を書き換えても属性は不変
    fut = {**base, "202501010301": race("202501010301", "2025-03-05", 1, 30.0, 30.0), "202501010401": race("202501010401", "2025-09-05", 1, 30.0, 30.0)}
    assert make_att_fn(fut)(row) == a, "対象日以降の情報が属性に影響してはならない"
    r = att_row({"x": 1}, {"front_flag": 1.0, "bias": -1, "l3rank": 5.0, "last_pace_num": 1.0, "silver_gap": 0.2})
    assert r["att_bias_x_front"] == -1 and r["att_l3rank"] == 5.0 and r["att_lastpace"] == 1.0 and r["att_silver_gap"] == 0.2
    assert att_row({}, {"front_flag": None, "bias": 0})["att_bias_x_front"] is None, "脚質不明なら交互作用は欠損"
    print("pdca_att.py 自己テストOK(as-of属性・対象日以降の不変性・欠損の扱い)")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
