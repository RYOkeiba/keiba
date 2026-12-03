"""gen4 探索（探索記録のみ。仮説採否には使わない）。
(1) SPEED と CLS2 の重みの格子（0.25/0.5/1.0 × 0.25/0.5/1.0、温度 0.5 固定）。
(2) 残りの馬単位特徴 WT・PACE・FIT・BASIC の単独評価（重み 0.5、温度 0.5）。
全個体で同一レース集合・同一窓（暦四半期）の市場ベースラインを併記。L3F は gen3 の固定尺度を用いる（ここでは使わない）。
使い方: python3 gen4_search.py <v3.json> <v2B.json> <exploration.json> <out.json>
"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen2_eval_round2 import build_v4, individual
from gen3_eval import window_logloss
from evaluate_population import evaluate_individual
from market_baseline import market_logloss
from population import create_population

T = 0.5


def main(v3, v2, expl, out):
    snap = build_v4(v3, v2)
    src = json.load(open(expl, encoding="utf-8"))
    src_map = {r["race_id"]: r for r in (src["races"] if "races" in src else list(src.values()))}
    w0 = dict(create_population(size=5, seed=0)[4].params.feature_weights)
    rows = []
    for ws in (0.25, 0.5, 1.0):
        for wc in (0.25, 0.5, 1.0):
            w = dict(w0); w["SPEED"] = ws; w["CLS2"] = wc
            rows.append((f"GRID-SPEED{ws}-CLS2{wc}", w, T))
    for f in ("WT", "PACE", "FIT", "BASIC"):
        w = dict(w0); w[f] = 0.5
        rows.append((f"SINGLE-{f}", w, T))
    res = {"snapshot_id": snap["snapshot_id"], "temperature": T,
           "market_baseline_all": market_logloss(snap, src_map), "individuals": {}, "windows": {}}
    for iid, w, t in rows:
        ind = individual(iid, w, t)
        rec = evaluate_individual(ind, snap)
        res["individuals"][iid] = {"fitness_log_loss": rec["fitness_log_loss"], "weights": {k: w[k] for k in w if k in ("SPEED", "CLS2", "WT", "PACE", "FIT", "BASIC") and w[k] != 0.0}}
        res["windows"][iid] = window_logloss(snap, src_map, ind.params)
    json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return res


if __name__ == "__main__":
    r = main(*sys.argv[1:5])
    print("market", round(r["market_baseline_all"]["logloss"], 4))
    for k, v in sorted(r["individuals"].items(), key=lambda kv: kv[1]["fitness_log_loss"]):
        print(f"{k:28s} {v['fitness_log_loss']:.4f}")
