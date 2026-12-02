#!/usr/bin/env python3
"""市場ベースライン（評価専用）。確定単勝オッズ proxy（historical_final_odds_proxy）から、各レースの勝率を
p_i = (1/odds_i) / sum_j(1/odds_j) で作り、勝者の対数損失を平均する。
- オッズは評価専用。特徴量・予想入力には使わない（本ファイルは予想器を作らない）。
- 結合キー: race_id（スナップショット）と horse_id（Release の horses[].horse_id）。
- 欠損: 全馬の odds が正の数で揃わないレースは除外し、件数を報告する。同着（勝馬2頭以上）のレースは除外。
- 入力: 探索側スナップショット（build_snapshot.py の出力）と、Release の探索側 exploration.json（odds を含む）。
"""
from __future__ import annotations
import argparse, json, math, sys


def market_logloss(snapshot: dict, source: dict) -> dict:
    odds_by_race = {rid: {str(h.get("horse_id")): h.get("odds") for h in r.get("horses", [])} for rid, r in source.items()}
    total, n, skipped = 0.0, 0, {"missing_odds": 0, "dead_heat": 0, "no_source": 0}
    for race in snapshot["races"]:
        rid = race["race_id"]
        if rid not in odds_by_race:
            skipped["no_source"] += 1; continue
        winners = [str(h["horse_id"]) for h in race["horses"] if h.get("finish_position") == 1]
        if len(winners) != 1:
            skipped["dead_heat"] += 1; continue
        o = odds_by_race[rid]
        inv = {}
        ok = True
        for h in race["horses"]:
            v = o.get(str(h["horse_id"]))
            if not isinstance(v, (int, float)) or v <= 0:
                ok = False; break
            inv[str(h["horse_id"])] = 1.0 / float(v)
        if not ok:
            skipped["missing_odds"] += 1; continue
        s = sum(inv.values())
        total += -math.log(inv[winners[0]] / s)
        n += 1
    return {"logloss": total / n, "n_races": n, "skipped": skipped, "definition": "p_i=(1/odds_i)/sum(1/odds_j); 勝者の -log p"}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--source", required=True)
    a = ap.parse_args()
    snap = json.load(open(a.snapshot, encoding="utf-8"))
    src = json.load(open(a.source, encoding="utf-8"))
    print(json.dumps(market_logloss(snap, src), ensure_ascii=False, indent=1))
