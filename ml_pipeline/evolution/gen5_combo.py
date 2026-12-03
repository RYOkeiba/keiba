"""gen5（探索記録のみ）。(1) PACE + SPEED 0.5 + CLS2 1.0（温度 0.5、PACE 0.5 から）を四半期別に評価。
(2) FIT・BASIC・WT の重みの符号と尺度の確認（単独で、重み ±0.25・±0.5・温度 0.5）。
出力: 対数損失と暦四半期の窓（市場ベースライン併記）。"""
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
    sm = {r["race_id"]: r for r in (src["races"] if "races" in src else list(src.values()))}
    w0 = dict(create_population(size=5, seed=0)[4].params.feature_weights)
    res = {"snapshot_id": snap["snapshot_id"], "market_baseline_all": market_logloss(snap, sm),
           "combo": {}, "sign_scale": {}}
    combo = dict(w0); combo["SPEED"] = 0.5; combo["CLS2"] = 1.0; combo["PACE"] = 0.5
    ind = individual("COMBO-PACE-SPEED-CLS2", combo, T)
    res["combo"] = {"fitness_log_loss": evaluate_individual(ind, snap)["fitness_log_loss"],
                    "weights": {k: combo[k] for k in ("SPEED", "CLS2", "PACE")},
                    "windows": window_logloss(snap, sm, ind.params)}
    base = dict(w0)
    res["baseline_T05"] = {"fitness_log_loss": evaluate_individual(individual("B", base, T), snap)["fitness_log_loss"]}
    for f in ("FIT", "BASIC", "WT"):
        for w in (-0.5, -0.25, 0.25, 0.5):
            x = dict(w0); x[f] = w
            res["sign_scale"][f"{f}={w}"] = evaluate_individual(individual(f"S-{f}-{w}", x, T), snap)["fitness_log_loss"]
    json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return res


if __name__ == "__main__":
    r = main(*sys.argv[1:5])
    print("market", round(r["market_baseline_all"]["logloss"], 4), "baseline T0.5", round(r["baseline_T05"]["fitness_log_loss"], 4))
    print("COMBO", round(r["combo"]["fitness_log_loss"], 4))
    for k, v in r["sign_scale"].items():
        print(k, round(v, 4))
