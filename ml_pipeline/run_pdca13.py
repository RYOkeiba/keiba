#!/usr/bin/env python3
"""PDCA#13: 履歴特徴量のラベル正規化(過去勝率系を真の1着へ)のモデル品質指標。事前登録は PDCA_LOG.md「PDCA#13 事前登録」。

賭け方に依存しない指標として、Test全レース版の**勝率予測の対数損失**を、市場内包確率・系統C(履歴=旧定義)・系統D(履歴=真の1着)で比較する。
- 対象: 真の勝ち馬がちょうど1頭のレース(同着1着のレースは除外)。同じレース集合でC・D・市場を比較する。
- 損失: −log(レース内で正規化した確率[勝ち馬])。model_probはレース内で正規化し直す。市場はscripts/probability_model.market_implied_probabilities。
- D−Cのレース単位差の平均と95%CI(正規近似)。判定(事前登録): ①線形で差の95%CIの上限<0 → 「改善あり」、それ以外 → 「検出可能な変化なし」。
使い方: python3 run_pdca13.py [--selftest]
"""
from __future__ import annotations

import argparse
import math
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from probability_model import market_implied_probabilities  # noqa: E402


def race_nll(rows: list[dict], kind: str) -> float | None:
    """1レース分の対数損失。kind='model'|'market'。勝ち馬が1頭でない/確率が0以下ならNone(除外)。"""
    winners = [r for r in rows if r["target"] == 1]
    if len(winners) != 1 or any(r["odds"] is None for r in rows):
        return None
    if kind == "market":
        probs = market_implied_probabilities({str(i): r["odds"] for i, r in enumerate(rows)})
        p = {i: probs[str(i)] for i in range(len(rows))}
    else:
        tot = sum(r["model_prob"] for r in rows)
        p = {i: r["model_prob"] / tot for i, r in enumerate(rows)}
    pw = p[rows.index(winners[0])]
    return -math.log(pw) if pw > 0 else None


def per_race_losses(test_rows: list[dict]) -> dict[str, dict[str, float]]:
    by: dict[str, list[dict]] = {}
    for r in test_rows:
        by.setdefault(r["race_id"], []).append(r)
    out = {}
    for rid, rows in by.items():
        m, k = race_nll(rows, "model"), race_nll(rows, "market")
        if m is not None and k is not None:
            out[rid] = {"model": m, "market": k}
    return out


def paired_ci(diffs: list[float]) -> tuple[float, float, float]:
    """差の平均と95%CI(正規近似)。"""
    n = len(diffs)
    mean = sum(diffs) / n
    var = sum((d - mean) ** 2 for d in diffs) / (n - 1)
    se = math.sqrt(var / n)
    return mean, mean - 1.96 * se, mean + 1.96 * se


def compare(cache_c: dict, cache_d: dict) -> list[dict]:
    rows = []
    for model in cache_c["scopes"]["全レース版"]["models"]:
        tests = {}
        for name, cache in (("C", cache_c), ("D", cache_d)):
            tests[name] = per_race_losses([r for w in cache["scopes"]["全レース版"]["models"][model] for r in w["test"]])
        common = sorted(set(tests["C"]) & set(tests["D"]))
        dc = [tests["D"][r]["model"] - tests["C"][r]["model"] for r in common]
        mean, lo, hi = paired_ci(dc)
        rows.append({
            "model": model, "n_races": len(common),
            "market": sum(tests["C"][r]["market"] for r in common) / len(common),
            "C": sum(tests["C"][r]["model"] for r in common) / len(common),
            "D": sum(tests["D"][r]["model"] for r in common) / len(common),
            "D_minus_C": mean, "ci_low": lo, "ci_high": hi,
            "improved": hi < 0,
        })
    return rows


def selftest() -> None:
    r = lambda i, o, p, t: {"race_id": "R", "odds": o, "model_prob": p, "target": t}  # noqa: E731
    race = [r(0, 2.0, 0.5, 1), r(1, 4.0, 0.3, 0), r(2, 8.0, 0.2, 0)]
    assert abs(race_nll(race, "model") + math.log(0.5)) < 1e-12
    assert abs(race_nll([{**x, "model_prob": x["model_prob"] * 2} for x in race], "model") + math.log(0.5)) < 1e-12, "レース内で正規化される"
    assert race_nll([r(0, 2.0, .5, 1), r(1, 4.0, .5, 1)], "model") is None, "同着1着(勝ち馬が2頭)は除外"
    assert race_nll([r(0, 2.0, .5, 0), r(1, 4.0, .5, 0)], "model") is None, "勝ち馬なしは除外"
    assert race_nll(race, "market") > 0
    mean, lo, hi = paired_ci([-0.01, -0.02, -0.015, -0.012, -0.018])
    assert mean < 0 and hi < 0 and lo < mean < hi
    m2, lo2, hi2 = paired_ci([0.01, -0.01, 0.02, -0.02])
    assert lo2 < 0 < hi2, "符号が混在する差のCIは0をまたぐ"
    mk = lambda probs: {"scopes": {"全レース版": {"models": {"①": [{"test": [  # noqa: E731
        {"race_id": f"R{k}", "odds": o, "model_prob": p, "target": t}
        for k in range(30) for o, p, t in ((2.0, probs[0], 1), (4.0, probs[1], 0), (8.0, probs[2], 0))]}]}}}}
    res = compare(mk((0.5, 0.3, 0.2)), mk((0.6, 0.25, 0.15)))
    assert len(res) == 1 and res[0]["n_races"] == 30 and res[0]["D"] < res[0]["C"], res
    assert abs(res[0]["D_minus_C"] - (math.log(0.5) - math.log(0.6))) < 1e-12
    print("run_pdca13.py 自己テストOK(対数損失・同着除外・レース内正規化・ペア差CI・C/D比較)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        sys.exit(0)
    import run_pdca4
    c = run_pdca4.load_or_build_cache("pdca9", False, "win", "mod")
    d = run_pdca4.load_or_build_cache("pdca9", False, "win", "win")
    print("\n### PDCA#13 勝率予測の対数損失(Test、全レース版、真の勝ち馬が1頭のレースのみ。小さいほど良い)")
    print("| モデル | レース数 | 市場 | C(履歴=旧) | D(履歴=真の1着) | D−C(平均) | 95%CI | 判定 |")
    print("|---|---|---|---|---|---|---|---|")
    for r in compare(c, d):
        print(f"| {r['model']} | {r['n_races']} | {r['market']:.4f} | {r['C']:.4f} | {r['D']:.4f} | {r['D_minus_C']:+.5f} | "
              f"[{r['ci_low']:+.5f}, {r['ci_high']:+.5f}] | {'改善あり' if r['improved'] else '検出可能な変化なし'} |")
