#!/usr/bin/env python3
"""race_attributes: 4大属性(ラップ展開・当日バイアス・時系列オッズ歪み・騎手2〜3着率)の抽出器(PDCA#16)。

定義の正本は PDCA_LOG.md「PDCA#16 事前登録」。全て**as-of**: 対象レースの発走前に確定している情報だけを使う。
- ラップ展開: 過去レースの確定結果から(対象レース自身は使わない)。馬の履歴属性は対象日より厳密に前のレースのみ。
- 当日バイアス: 同日・同場・同馬場で race_no が小さい先行レースのみ。
- 時系列オッズ歪み: Phase3a/3cのスナップショットのうち fetched_at < post_time のものだけ(取得時刻が不明なものは使わない)。
- 騎手2〜3着率: 対象日より厳密に前のレースのみ。
純関数(入力のみに依存)。DB・ネットワーク・モデルファイルには触れない。
使い方: python3 race_attributes.py --selftest
"""
from __future__ import annotations

import bisect
import math
import os
import sys
from collections import defaultdict
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))

PACE_THRESHOLD = 0.25          # 秒/200m(記述用の固定値)
BIAS_SHARE = 0.6               # 前/後・内/外の偏りとみなす割合
FRONT_MAX, BACK_MIN = 0.35, 0.65
INSIDE_DRAW_MAX = 4            # 枠番≤4を内
DRIFT = 0.15                   # ln(odds_3c/odds_3a) の閾値
MIN_RIDES = 5                  # 騎手の最小サンプル
MIN_BIAS_RACES, MIN_BIAS_SAMPLES = 2, 6


# ── 1. ラップ展開 ─────────────────────────────────────────────────────────
def pace_balance(winner_time: float | None, last3f: float | None, distance: int | None) -> float | None:
    """前半区間(距離−600m)の200mあたり時間 f=(T−L3)/((d−600)/200) と、後半3Fの200mあたり l=L3/3 の差 l−f(秒/200m)。"""
    if not winner_time or not last3f or not distance or distance <= 600:
        return None
    f = (winner_time - last3f) / ((distance - 600) / 200)
    return last3f / 3 - f


def pace_class(pb: float | None) -> str | None:
    if pb is None:
        return None
    return "前傾(ハイ)" if pb >= PACE_THRESHOLD else "後傾(スロー)" if pb <= -PACE_THRESHOLD else "平均"


def race_pace(race: dict) -> dict | None:
    """レースの確定結果(勝ち馬のタイム・上がり3F)からペース指標。勝ち馬が複数(同着)なら先頭の1頭。"""
    w = next((h for h in race.get("horses", []) if h.get("finish_position") == 1), None)
    if w is None:
        return None
    pb = pace_balance(w.get("finish_time_sec"), w.get("last_3f_sec"), race.get("distance_m"))
    return None if pb is None else {"pace_balance": pb, "pace_class": pace_class(pb)}


def last3f_ranks(race: dict) -> dict[str, int]:
    """同レース内の上がり3F順位(1=最速、同タイムは同順位)。horse_id→順位。"""
    hs = [h for h in race.get("horses", []) if h.get("horse_id") and h.get("last_3f_sec")]
    out = {}
    for h in hs:
        out[h["horse_id"]] = 1 + sum(1 for o in hs if o["last_3f_sec"] < h["last_3f_sec"])
    return out


class History:
    """歴史キャッシュ(race_id→レース)から、as-of問い合わせ用の索引を作る。"""

    def __init__(self, races: dict):
        self.horse: dict[str, tuple[list[str], list[dict]]] = {}
        self.jockey: dict[str, tuple[list[str], list[dict]]] = {}
        hrows, jrows = defaultdict(list), defaultdict(list)
        for rid, r in races.items():
            d = r.get("race_date")
            if not d:
                continue
            rp, ranks = race_pace(r), last3f_ranks(r)
            for h in r.get("horses", []):
                pos = h.get("finish_position")
                pos = pos if isinstance(pos, int) and not isinstance(pos, bool) else None
                if h.get("horse_id"):
                    hrows[h["horse_id"]].append((d, rid, {"pace_class": rp["pace_class"] if rp else None, "l3_rank": ranks.get(h["horse_id"]), "pos": pos}))
                if h.get("jockey_id") and pos is not None:
                    jrows[h["jockey_id"]].append((d, rid, {"course": course_key(r), "pos": pos}))
        for store, rows in ((self.horse, hrows), (self.jockey, jrows)):
            for k, lst in rows.items():
                lst.sort(key=lambda x: (x[0], x[1]))
                store_k = ([x[0] for x in lst], [x[2] for x in lst])
                store[k] = store_k


def course_key(race: dict) -> str:
    d = race.get("distance_m") or 0
    band = "≤1400" if d <= 1400 else "1401-1800" if d <= 1800 else "1801-2200" if d <= 2200 else "≥2201"
    return f"{race.get('surface')}-{band}"


def horse_pace_history(hist: History, horse_id: str, as_of: str) -> dict:
    """直前走のペース区分と、直近3走の上がり3F順位の平均(対象日より厳密に前)。"""
    dates, rows = hist.horse.get(horse_id, ([], []))
    k = bisect.bisect_left(dates, as_of)
    past = rows[:k]
    ranks = [r["l3_rank"] for r in past[-3:] if r["l3_rank"] is not None]
    return {"last_pace_class": past[-1]["pace_class"] if past else None, "avg_l3_rank_last3": sum(ranks) / len(ranks) if ranks else None, "n_past": len(past)}


# ── 2. 当日バイアス ───────────────────────────────────────────────────────
def day_bias(earlier: list[dict]) -> dict:
    """earlier: 同日・同場・同馬場で race_no が小さい確定レース(horses付き、passage/draw/finish_position/head_count)。
    呼び出し側が race_no < 対象 のレースだけを渡す責任を持つ(本関数は渡された範囲だけを見る)。"""
    samples = []
    n_races = 0
    for r in earlier:
        hc = r.get("head_count") or len(r.get("horses", []))
        got = False
        for h in r.get("horses", []):
            pos = h.get("finish_position")
            if isinstance(pos, int) and 1 <= pos <= 3:
                try:
                    rel = int(str(h.get("passage")).split("-")[-1]) / hc if h.get("passage") and hc else None
                except ValueError:
                    rel = None
                samples.append((rel, h.get("draw")))
                got = True
        n_races += got
    n = len(samples)
    out = {"front_back": None, "inside_outside": None, "n_races": n_races, "n_samples": n}
    if n_races < MIN_BIAS_RACES or n < MIN_BIAS_SAMPLES:
        return out
    rels = [s[0] for s in samples if s[0] is not None]
    if rels:
        if sum(x <= FRONT_MAX for x in rels) / len(rels) >= BIAS_SHARE:
            out["front_back"] = "前"
        elif sum(x >= BACK_MIN for x in rels) / len(rels) >= BIAS_SHARE:
            out["front_back"] = "後"
    draws = [s[1] for s in samples if s[1] is not None]
    if draws:
        share = sum(d <= INSIDE_DRAW_MAX for d in draws) / len(draws)
        out["inside_outside"] = "内" if share >= BIAS_SHARE else "外" if share <= 1 - BIAS_SHARE else None
    return out


def earlier_same_day(races: dict, race: dict) -> list[dict]:
    """同日・同場・同馬場で race_no が対象より小さいレース(対象自身・以降は含めない)。"""
    no = int(race["race_id"][-2:])
    return [r for rid, r in races.items() if r.get("race_date") == race["race_date"] and r.get("basho") == race.get("basho")
            and r.get("surface") == race.get("surface") and int(rid[-2:]) < no]


# ── 3. 時系列オッズ歪み ───────────────────────────────────────────────────
def odds_drift(snaps: dict[str, dict], post_time: str) -> dict[int, dict]:
    """snaps: {'phase3a': {'fetched_at': iso|None, 'horses': [{'umaban','odds'}]}, 'phase3c': ...}。
    fetched_at が None または発走時刻以降のスナップショットは使わない。3aと3cの両方でオッズがある馬だけ drift=ln(odds_3c/odds_3a)。"""
    pt = datetime.fromisoformat(post_time)

    def usable(s):
        return s is not None and s.get("fetched_at") and datetime.fromisoformat(s["fetched_at"]) < pt

    a, c = snaps.get("phase3a"), snaps.get("phase3c")
    if not (usable(a) and usable(c)):
        return {}
    oa = {h["umaban"]: h["odds"] for h in a["horses"] if h.get("odds")}
    out = {}
    for h in c["horses"]:
        u, o3c = h.get("umaban"), h.get("odds")
        if u in oa and o3c:
            d = math.log(o3c / oa[u])
            out[u] = {"drift": d, "label": "売れ" if d <= -DRIFT else "売れず" if d >= DRIFT else "変化小"}
    return out


# ── 4. 騎手2〜3着率 ───────────────────────────────────────────────────────
def jockey_place_rates(hist: History, jockey_id: str, course: str, as_of: str) -> dict | None:
    dates, rows = hist.jockey.get(jockey_id, ([], []))
    k = bisect.bisect_left(dates, as_of)
    past = [r for r in rows[:k] if r["course"] == course]
    n = len(past)
    if n < MIN_RIDES:
        return None
    p1, p2, p3 = (sum(1 for r in past if r["pos"] == i) / n for i in (1, 2, 3))
    return {"n": n, "win_rate": p1, "rate2": p2, "rate3": p3, "silver_gap": p2 + p3 - p1}


def selftest() -> None:
    # ラップ: d=1600, T=96.0, L3=36.0 → f=(60.0)/(5.0)=12.0, l=12.0 → 0(平均)。T=95.4 → f=11.88 → pb=+0.12(平均)。L3=37.5,T=96 → f=(58.5)/5=11.7, l=12.5 → +0.8(前傾)
    assert abs(pace_balance(96.0, 36.0, 1600) - 0.0) < 1e-12
    assert pace_class(pace_balance(96.0, 37.5, 1600)) == "前傾(ハイ)" and abs(pace_balance(96.0, 37.5, 1600) - 0.8) < 1e-12
    assert pace_class(pace_balance(96.0, 34.5, 1600)) == "後傾(スロー)"   # f=(61.5)/5=12.3, l=11.5 → -0.8
    assert pace_class(0.25) == "前傾(ハイ)" and pace_class(0.2499) == "平均" and pace_class(-0.25) == "後傾(スロー)" and pace_class(None) is None
    assert pace_balance(96.0, 36.0, 600) is None and pace_balance(None, 36.0, 1600) is None and pace_balance(96.0, None, 1600) is None
    race = {"distance_m": 1600, "horses": [{"horse_id": "a", "finish_position": 1, "finish_time_sec": 96.0, "last_3f_sec": 37.5},
                                           {"horse_id": "b", "finish_position": 2, "finish_time_sec": 96.2, "last_3f_sec": 36.0},
                                           {"horse_id": "c", "finish_position": 3, "finish_time_sec": 96.5, "last_3f_sec": 36.0},
                                           {"horse_id": "d", "finish_position": 4, "finish_time_sec": 97.0, "last_3f_sec": None}]}
    assert race_pace(race)["pace_class"] == "前傾(ハイ)"
    assert last3f_ranks(race) == {"b": 1, "c": 1, "a": 3}, last3f_ranks(race)   # 同タイムは同順位、その次は3位
    # 履歴: 対象日より厳密に前のみ。直前走のペース区分・上がり順位の直近3走平均
    def mk(rid, date, l3a, l3b):
        return {"race_date": date, "distance_m": 1600, "surface": "turf", "horses": [
            {"horse_id": "H", "jockey_id": "J", "finish_position": 1, "finish_time_sec": 96.0, "last_3f_sec": l3a},
            {"horse_id": "G", "jockey_id": "K", "finish_position": 2, "finish_time_sec": 96.3, "last_3f_sec": l3b}]}
    races = {"r1": mk("r1", "2024-01-01", 37.5, 36.0), "r2": mk("r2", "2024-02-01", 36.0, 36.5), "r3": mk("r3", "2024-03-01", 36.4, 36.0),
             "r4": mk("r4", "2024-04-01", 36.0, 35.0)}
    hist = History(races)
    p = horse_pace_history(hist, "H", "2024-04-01")  # r4自身(同日)は含めない
    assert p["n_past"] == 3 and p["last_pace_class"] == "平均" and abs(p["avg_l3_rank_last3"] - (2 + 1 + 2) / 3) < 1e-12, p
    # r1: Hの上がり37.5(2頭中2位)、r2: 36.0(1位)、r3: 36.4(2位) → 平均(2+1+2)/3
    assert horse_pace_history(hist, "H", "2024-01-01")["n_past"] == 0 and horse_pace_history(hist, "H", "2024-01-01")["last_pace_class"] is None
    # 不変性: 対象日以降のレースを書き換えても過去の属性は変わらない
    races2 = {**races, "r4": mk("r4", "2024-04-01", 30.0, 30.0), "r5": mk("r5", "2024-09-01", 30.0, 30.0)}
    assert horse_pace_history(History(races2), "H", "2024-04-01") == p, "未来情報(対象日以降)が属性に影響してはならない"
    # 当日バイアス: 先行レース3つ(各3着内3頭=9サンプル)で前が6/9≥0.6 → 前。draw≤4が7/9≥0.6 → 内
    def er(no, rels, draws, hc=10):
        return {"race_id": f"2025060101{no:02d}", "race_date": "2025-01-05", "basho": "中山", "surface": "turf", "head_count": hc, "horses": [
            {"finish_position": i + 1, "passage": f"1-{max(1, round(rel * hc))}", "draw": dr} for i, (rel, dr) in enumerate(zip(rels, draws))]}
    e = [er(1, [.1, .2, .3], [1, 2, 3]), er(2, [.2, .3, .8], [4, 5, 2]), er(3, [.1, .9, .8], [1, 8, 3])]
    b = day_bias(e)
    assert b == {"front_back": "前", "inside_outside": "内", "n_races": 3, "n_samples": 9}, b
    assert day_bias(e[:1])["front_back"] is None and day_bias(e[:1])["n_races"] == 1, "先行レース2件未満はNone"
    assert day_bias([er(1, [.1, .2], [1, 2]), er(2, [.1, .3], [1, 2])])["front_back"] is None, "3着内サンプル<6はNone"
    back = day_bias([er(1, [.9, .8, .7], [6, 7, 8]), er(2, [.9, .7, .1], [5, 6, 7])])
    assert back["front_back"] == "後" and back["inside_outside"] == "外", back
    # earlier_same_day: race_noが対象より小さいものだけ(対象自身・以降は含めない)
    pool = {r["race_id"]: r for r in e}
    pool["202506010199"] = {**er(99, [.1], [1]), "race_id": "202506010199"}
    tgt = {"race_id": "202506010103", "race_date": "2025-01-05", "basho": "中山", "surface": "turf"}
    assert {r["race_id"] for r in earlier_same_day(pool, tgt)} == {"202506010101", "202506010102"}
    # 時系列オッズ歪み: 3aと3cの両方が発走前に取得済みのときだけ。発走後・取得時刻不明は使わない
    s3a = {"fetched_at": "2026-12-06T14:50:00", "horses": [{"umaban": 1, "odds": 5.0}, {"umaban": 2, "odds": 10.0}, {"umaban": 3, "odds": 8.0}]}
    s3c = {"fetched_at": "2026-12-06T15:30:00", "horses": [{"umaban": 1, "odds": 4.0}, {"umaban": 2, "odds": 11.0}, {"umaban": 3, "odds": 12.0}, {"umaban": 4, "odds": 3.0}]}
    d = odds_drift({"phase3a": s3a, "phase3c": s3c}, "2026-12-06T15:40:00")
    assert set(d) == {1, 2, 3} and d[1]["label"] == "売れ" and d[2]["label"] == "変化小" and d[3]["label"] == "売れず", d
    assert abs(d[1]["drift"] - math.log(4.0 / 5.0)) < 1e-12
    assert odds_drift({"phase3a": s3a, "phase3c": {**s3c, "fetched_at": "2026-12-06T15:41:00"}}, "2026-12-06T15:40:00") == {}, "発走後のスナップショットは使わない"
    assert odds_drift({"phase3a": s3a, "phase3c": {**s3c, "fetched_at": None}}, "2026-12-06T15:40:00") == {}, "取得時刻が不明なものは使わない"
    assert odds_drift({"phase3a": s3a}, "2026-12-06T15:40:00") == {}
    # 騎手2〜3着率: コース別・対象日より前・5走未満はNone
    jr = {}
    for i, pos in enumerate([1, 2, 2, 3, 3, 4]):
        jr[f"j{i}"] = {"race_date": f"2024-0{i + 1}-01", "distance_m": 1600, "surface": "turf",
                       "horses": [{"horse_id": f"x{i}", "jockey_id": "J", "finish_position": pos}]}
    jr["jd"] = {"race_date": "2024-02-15", "distance_m": 2400, "surface": "turf", "horses": [{"horse_id": "y", "jockey_id": "J", "finish_position": 1}]}
    jh = History(jr)
    assert jockey_place_rates(jh, "J", "turf-1401-1800", "2024-05-01") is None, "このコースは4走<5"
    q = jockey_place_rates(jh, "J", "turf-1401-1800", "2024-06-01")  # 1,2,2,3,3 の5走(6走目=6/1は含めない)
    assert q["n"] == 5 and abs(q["win_rate"] - 0.2) < 1e-12 and abs(q["rate2"] - 0.4) < 1e-12 and abs(q["rate3"] - 0.4) < 1e-12 and abs(q["silver_gap"] - 0.6) < 1e-12, q
    assert jockey_place_rates(jh, "J", "turf-1401-1800", "2099-01-01")["n"] == 6, "未来(対象日より後)が入っていなければ全て過去として使える"
    jr2 = {**jr, "jfuture": {"race_date": "2024-06-01", "distance_m": 1600, "surface": "turf", "horses": [{"horse_id": "z", "jockey_id": "J", "finish_position": 1}]}}
    assert jockey_place_rates(History(jr2), "J", "turf-1401-1800", "2024-06-01") == q, "当日・未来のレース結果は含めない(不変性)"
    print("race_attributes.py 自己テストOK(ラップ・当日バイアス・時系列オッズ・騎手2〜3着率・as-of不変性・サンプル不足None)")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
