"""第2世代の評価（第2ラウンド・探索記録のみ。仮説採否には使わない）。
全 9,367 レースの同一集合で、個体の対数損失と市場ベースラインを並記する。
入力: v3（馬単位特徴 SPEED・L3F・FIT・WT・PACE・BASIC・CLS2）と v2-B（recent_form・jockey_rate・trainer_rate）を
race_id・horse_id で結合した v4 スナップショット、探索側 exploration.json（市場ベースライン用のオッズ）。
使い方: python3 gen2_eval_round2.py <v3.json> <v2B.json> <exploration.json> <out.json>
"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import model_v1 as m
from population import Individual, create_population
from evaluate_population import evaluate_individual
from market_baseline import market_logloss

NEW = ["SPEED", "L3F", "FIT", "WT", "PACE", "BASIC", "CLS2"]
OLD = ["recent_form", "jockey_rate", "trainer_rate"]


def build_v4(v3_path, v2_path):
    v3 = json.load(open(v3_path, encoding="utf-8"))
    v2 = json.load(open(v2_path, encoding="utf-8"))
    old = {(r["race_id"], str(h["horse_id"])): h["features"] for r in v2["races"] for h in r["horses"]}
    races = []
    for r in v3["races"]:
        horses = []
        for h in r["horses"]:
            key = (r["race_id"], str(h["horse_id"]))
            if key not in old:
                continue
            feats = dict(h["features"])
            for k in OLD:
                feats[k] = old[key][k]
            horses.append({"horse_id": str(h["horse_id"]), "features": feats,
                           "place_rate_3": None, "finish_position": h["finish_position"]})
        if horses and sum(1 for h in horses if h["finish_position"] == 1) == 1:
            races.append({"race_id": r["race_id"], "race_date": r["race_date"], "segment": r["segment"], "horses": horses})
    return {"snapshot_id": "release-exploration-cutoff-2025-10-01-v4-gen2r2", "races": races}


def individual(iid, weights, temperature):
    base = create_population(size=5, seed=0)[4]  # 第1世代の最良（ind-05）
    p = m.ModelParams(feature_weights=dict(weights), temperature=temperature,
                      segment_weights=dict(base.params.segment_weights), seed=base.params.seed)
    return Individual(individual_id=iid, generation=2, parent_id="ind-05", origin_id=base.origin_id,
                      params=p, lineage=[{"kind": "gen2_round2", "changes": {"id": iid}}])


def main(v3, v2, expl, out):
    snap = build_v4(v3, v2)
    src = json.load(open(expl, encoding="utf-8"))
    src_map = {r["race_id"]: r for r in (src["races"] if "races" in src else list(src.values()))}
    base5 = create_population(size=5, seed=0)[4].params
    w0 = dict(base5.feature_weights)
    results = {"snapshot_id": snap["snapshot_id"], "n_races": len(snap["races"]),
               "market_baseline": market_logloss(snap, src_map), "individuals": []}
    rows = [("G00-ind05", w0, base5.temperature)]
    for f in NEW:
        w = dict(w0)
        w[f] = 0.5
        rows.append((f"G-add-{f}", w, base5.temperature))
    for iid, w, t in rows:
        rec = evaluate_individual(individual(iid, w, t), snap)
        results["individuals"].append({"id": iid, "fitness_log_loss": rec["fitness_log_loss"],
                                       "n_races": rec["n_races"], "features": sorted(w)})
    best = min(results["individuals"], key=lambda x: x["fitness_log_loss"])
    add_names = [f for f in NEW if best["id"] == f"G-add-{f}"]
    base_w = dict(w0)
    if add_names:
        base_w[add_names[0]] = 0.5
    for t in (0.2, 0.3, 0.5, 1.0):
        rec = evaluate_individual(individual(f"G-temp-{t}", base_w, t), snap)
        results["individuals"].append({"id": f"G-temp-{t}", "fitness_log_loss": rec["fitness_log_loss"],
                                       "n_races": rec["n_races"], "temperature": t})
    json.dump(results, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return results


if __name__ == "__main__":
    r = main(*sys.argv[1:5])
    print(json.dumps({"market_baseline": r["market_baseline"]["logloss"], "n": r["n_races"]}, ensure_ascii=False))
    for x in r["individuals"]:
        print(x["id"], round(x["fitness_log_loss"], 4))
