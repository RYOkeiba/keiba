"""第2世代の誤差分析（探索記録のみ・採否に使わない）。引数: 探索側スナップショット, 探索側 exploration.json。
- 個体ごとの平坦さ（最大勝率・エントロピー）、勝馬の対数損失、本命的中率、校正（十分位）、セグメント別損失。
- 市場（確定オッズ proxy の正規化）と同じレース集合で比較。
- 温度の診断: 日付順の前 70%（Train）で最良の温度を選び、後 30%（Valid）で評価。Test・Lockbox は使わない。
"""
from __future__ import annotations
import json, math, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import model_v1 as m
from population import create_population


def _market_probs(race, odds_by_horse):
    inv = {}
    for h in race["horses"]:
        o = odds_by_horse.get(str(h["horse_id"]))
        if not isinstance(o, (int, float)) or o <= 0:
            return None
        inv[str(h["horse_id"])] = 1.0 / float(o)
    s = sum(inv.values())
    return {k: v / s for k, v in inv.items()}


def _entropy(ps):
    return -sum(p * math.log(p) for p in ps if p > 0)


def _pred_map(race, params, sid):
    out = m.predict_race(race, params=params, snapshot_id=sid)
    return {str(p["horse_id"]): float(p["win_probability"]) for p in out["predictions"]}, out


def analyse(snapshot, source, params):
    sid = snapshot["snapshot_id"]
    src = {r["race_id"]: r for r in (source["races"] if "races" in source else list(source.values()))}
    rows = []
    for race in snapshot["races"]:
        s = src.get(race["race_id"])
        if s is None:
            continue
        winners = [str(h["horse_id"]) for h in race["horses"] if h.get("finish_position") == 1]
        if len(winners) != 1:
            continue
        odds = {str(h.get("horse_id")): h.get("odds") for h in s.get("horses", [])}
        mk = _market_probs(race, odds)
        if mk is None:
            continue
        mp, _ = _pred_map(race, params, sid)
        rows.append({"race_id": race["race_id"], "date": race["race_date"], "segment": race["segment"],
                     "n": len(race["horses"]), "w": winners[0], "mp": mp, "mk": mk})
    rows.sort(key=lambda r: (r["date"], r["race_id"]))
    def ll(key, sel):
        vals = [-math.log(max(r[key][r["w"]], 1e-12)) for r in sel]
        return sum(vals) / len(vals) if vals else None
    out = {"n_races": len(rows)}
    out["flat_maxp_model"] = sum(max(r["mp"].values()) for r in rows) / len(rows)
    out["flat_maxp_market"] = sum(max(r["mk"].values()) for r in rows) / len(rows)
    out["entropy_model"] = sum(_entropy(r["mp"].values()) for r in rows) / len(rows)
    out["entropy_market"] = sum(_entropy(r["mk"].values()) for r in rows) / len(rows)
    out["logloss_model"] = ll("mp", rows)
    out["logloss_market"] = ll("mk", rows)
    hit_model = sum(1 for r in rows if max(r["mp"], key=r["mp"].get) == r["w"]) / len(rows)
    hit_fav = sum(1 for r in rows if max(r["mk"], key=r["mk"].get) == r["w"]) / len(rows)
    out["top1_hit_model"], out["top1_hit_market_fav"] = hit_model, hit_fav
    out["segments"] = {}
    for seg in ("turf", "dirt"):
        sel = [r for r in rows if r["segment"] == seg]
        out["segments"][seg] = {"n": len(sel), "model": ll("mp", sel), "market": ll("mk", sel)}
    # 校正（全馬の予測確率の十分位）
    pairs = [(p, 1 if h == r["w"] else 0) for r in rows for h, p in r["mp"].items()]
    pairs.sort()
    k = max(1, len(pairs) // 10)
    cal = []
    for i in range(0, len(pairs), k):
        chunk = pairs[i:i + k]
        cal.append({"mean_pred": sum(p for p, _ in chunk) / len(chunk), "observed": sum(y for _, y in chunk) / len(chunk), "n": len(chunk)})
    out["calibration_deciles"] = cal
    # 温度の診断（Train 前70% で選び Valid 後30% で評価）
    cut = int(len(rows) * 0.7)
    tr, va = rows[:cut], rows[cut:]
    best = None
    for T in (0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0, 2.0):
        p2 = m.ModelParams(feature_weights=dict(params.feature_weights), temperature=T, segment_weights=dict(params.segment_weights), seed=params.seed)
        tmp = []
        for r in tr:
            mp, _ = _pred_map(next(x for x in [None]) or {"race_id": r["race_id"]}, p2, sid) if False else (None, None)
        # 再計算（温度のみ変える）
        def run(sel):
            vals = []
            for r in sel:
                race = by_id[r["race_id"]]
                mp, _ = _pred_map(race, p2, sid)
                vals.append(-math.log(max(mp[r["w"]], 1e-12)))
            return sum(vals) / len(vals)
        loss_tr = run(tr)
        if best is None or loss_tr < best[1]:
            best = (T, loss_tr)
    out["temperature_diag"] = {"chosen_on_train": best[0], "train_logloss": best[1],
                               "valid_logloss_at_chosen": None}
    p2 = m.ModelParams(feature_weights=dict(params.feature_weights), temperature=best[0], segment_weights=dict(params.segment_weights), seed=params.seed)
    vals = [-math.log(max(_pred_map(by_id[r["race_id"]], p2, sid)[0][r["w"]], 1e-12)) for r in va]
    out["temperature_diag"]["valid_logloss_at_chosen"] = sum(vals) / len(vals)
    out["temperature_diag"]["valid_logloss_market"] = ll("mk", va)
    out["valid_n"] = len(va)
    return out


by_id = {}

if __name__ == "__main__":
    snap = json.load(open(sys.argv[1], encoding="utf-8"))
    source = json.load(open(sys.argv[2], encoding="utf-8"))
    by_id.update({r["race_id"]: r for r in snap["races"]})
    pop = create_population(size=10, seed=0)
    result = {}
    for ind in (0, 4):  # ind-01（大元）と ind-05（第1世代の最良）
        result[pop[ind].individual_id] = analyse(snap, source, pop[ind].params)
    print(json.dumps(result, ensure_ascii=False, indent=1, default=float))
