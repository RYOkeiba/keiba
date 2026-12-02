"""gen3 評価（探索記録のみ。仮説採否には使わない）。
(1) L3F の尺度を固定（秒を 10 秒単位に換算）して再評価。ラウンド2の L3F 結果は尺度誤りで無効。
(2) SPEED + CLS2 + 温度 0.5 の組み合わせ。
(3) 窓別（暦四半期）の対数損失。市場ベースラインは同じレース集合・同じ窓で算出。
使い方: python3 gen3_eval.py <v3.json> <v2B.json> <exploration.json> <out.json>
"""
import json
import sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import model_v1 as m
from gen2_eval_round2 import build_v4, individual, NEW, OLD
from population import create_population
from evaluate_population import evaluate_individual
from market_baseline import market_logloss

L3F_SCALE = 10.0  # 固定の換算係数（秒の 10 秒単位）。データに依存しない定数（時点の情報を使わない）


def scale_l3f(snap):
    for r in snap["races"]:
        for h in r["horses"]:
            if "L3F" in h["features"]:
                h["features"]["L3F"] = h["features"]["L3F"] / L3F_SCALE
    snap["snapshot_id"] += "-l3fscaled"
    return snap


def quarter_of(date_str):
    y, mth = int(date_str[:4]), int(date_str[5:7])
    return f"{y}Q{(mth - 1) // 3 + 1}"


def window_logloss(snap, src_map, params):
    """窓（暦四半期）ごとの対数損失（個体と市場）。同一レース集合。"""
    per = defaultdict(lambda: [0.0, 0])
    per_mk = defaultdict(lambda: [0.0, 0])
    from evaluate_population import _winner_id
    res = m.predict_snapshot({"snapshot_id": snap["snapshot_id"], "races": snap["races"]}, params=params)
    pmap = {r["race_id"]: r for r in res}
    for race in snap["races"]:
        wid = _winner_id(race)
        if wid is None:
            continue
        pr = pmap[race["race_id"]]
        probs = {str(p["horse_id"]): p["win_probability"] for p in pr["predictions"]}
        q = quarter_of(race["race_date"])
        per[q][0] += -__import__("math").log(max(probs.get(wid, 1e-12), 1e-12))
        per[q][1] += 1
        s = src_map.get(race["race_id"])
        if s is None:
            continue
        odds = {str(h.get("horse_id")): h.get("odds") for h in s.get("horses", [])}
        inv = {k: 1.0 / v for k, v in odds.items() if isinstance(v, (int, float)) and v > 0}
        if wid not in inv or not inv:
            continue
        tot = sum(inv.values())
        per_mk[q][0] += -__import__("math").log(inv[wid] / tot)
        per_mk[q][1] += 1
    return {q: {"n": per[q][1], "model": per[q][0] / per[q][1], "market": (per_mk[q][0] / per_mk[q][1]) if per_mk[q][1] else None}
            for q in sorted(per)}


def main(v3, v2, expl, out):
    snap = scale_l3f(build_v4(v3, v2))
    src = json.load(open(expl, encoding="utf-8"))
    src_map = {r["race_id"]: r for r in (src["races"] if "races" in src else list(src.values()))}
    base = create_population(size=5, seed=0)[4].params
    w0 = dict(base.feature_weights)
    rows = {}
    rows["G00-ind05"] = (w0, base.temperature)
    w_l3f = dict(w0); w_l3f["L3F"] = 0.5
    rows["G3-add-L3F-scaled"] = (w_l3f, base.temperature)
    w_combo = dict(w0); w_combo["SPEED"] = 0.5; w_combo["CLS2"] = 0.5
    rows["G3-SPEED-CLS2-T0.5"] = (w_combo, 0.5)
    results = {"snapshot_id": snap["snapshot_id"], "l3f_scale": L3F_SCALE,
               "market_baseline_all": market_logloss(snap, src_map), "individuals": {}, "windows": {}}
    for iid, (w, t) in rows.items():
        rec = evaluate_individual(individual(iid, w, t), snap)
        results["individuals"][iid] = {"fitness_log_loss": rec["fitness_log_loss"], "temperature": t,
                                       "features": sorted(w)}
        results["windows"][iid] = window_logloss(snap, src_map, individual(iid, w, t).params)
    json.dump(results, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return results


if __name__ == "__main__":
    r = main(*sys.argv[1:5])
    print("market(all)", round(r["market_baseline_all"]["logloss"], 4))
    for k, v in r["individuals"].items():
        print(k, round(v["fitness_log_loss"], 4))
