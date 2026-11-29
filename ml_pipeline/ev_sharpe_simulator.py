#!/usr/bin/env python3
"""ev-sharpe-simulator: EV閾値ベースのシミュレーションと採用判定。

設計方針(ユーザー依頼セクション1「期待値ベースの評価」「シャープレシオ重視」、
セクション4「定量評価と採用判定」):
- 「EV最大(argmax)の馬を買う」のではなく、**EVが閾値を超える候補すべてに賭ける**方式を使う。
  argmax方式は data/backtest/kikuka_ev_lesson.md の実例(19年分の菊花賞バックテストで
  毎年大穴馬ばかり選び18/19年全敗)で危険性が実証済み。
- 推定確率は市場内包確率側へ縮小推定(shrinkage)できるようにする。ただしshrinkageは
  万能薬ではない(lesson.mdでも「縮小推定しても選ばれる馬は変わらなかった」と明記)。
  本質的な対策は「十分なサンプル数が無い閾値は評価しない」こと(min_bets)。
- 数値の正はscripts/側(roi・sharpe_ratio等)に置き、ここではそれを呼び出すだけにする
  (CLAUDE.mdの「数値はscripts/の出力を正とする」原則をml_pipeline/にも適用)。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from compute_backtest_stats import roi, roi_excluding_max_payout, sharpe_ratio  # noqa: E402
from probability_model import market_implied_probabilities  # noqa: E402


def shrink_probability(model_prob: float, market_prob: float, shrinkage: float) -> float:
    """モデル推定確率を市場内包確率側へ縮小推定する。shrinkage=0なら完全にモデルを信用、
    shrinkage=1なら完全に市場に委ねる(=EVは控除率分マイナスになり何も買わなくなる)。
    """
    assert 0.0 <= shrinkage <= 1.0, "shrinkageは0〜1の範囲"
    return shrinkage * market_prob + (1.0 - shrinkage) * model_prob


def expected_value(prob: float, odds: float) -> float:
    return prob * odds - 1.0


def generate_bets_at_threshold(
    rows: list[dict], threshold: float, stake: int = 100, shrinkage: float = 0.0
) -> list[dict]:
    """rows: [{"race_id","odds","model_prob","market_prob","won"}, ...]
    EV(縮小推定後)が threshold 以上の行だけを「賭けた」ことにして払戻を計算する。
    """
    bets = []
    for r in rows:
        used_prob = shrink_probability(r["model_prob"], r["market_prob"], shrinkage)
        ev = expected_value(used_prob, r["odds"])
        if ev >= threshold:
            payout = stake * r["odds"] if r["won"] else 0
            bets.append({"race_id": r["race_id"], "stake": stake, "payout": payout, "ev": ev})
    return bets


def simulate_thresholds(
    rows: list[dict],
    thresholds: list[float],
    stake: int = 100,
    shrinkage: float = 0.0,
    min_bets: int = 20,
) -> list[dict]:
    """閾値ごとにROI・外れ値除外ROI・シャープレシオを計算する。
    min_bets未満のサンプルで出た「高回収率」は、オーバーフィットの温床として
    insufficient_sample=Trueでマークし、閾値探索(select_best_threshold)から除外する。
    """
    results = []
    for th in thresholds:
        bets = generate_bets_at_threshold(rows, th, stake=stake, shrinkage=shrinkage)
        n = len(bets)
        insufficient = n < min_bets
        sr = sharpe_ratio(bets) if n >= 2 else {"sharpe": None, "reliable": False}
        results.append({
            "threshold": th,
            "n_bets": n,
            "insufficient_sample": insufficient,
            "roi": roi(bets) if n > 0 else None,
            "roi_excluding_max_payout": roi_excluding_max_payout(bets) if n > 0 else None,
            "sharpe": sr["sharpe"],
            "sharpe_reliable": sr["reliable"],
        })
    return results


def select_best_threshold(results: list[dict]) -> dict | None:
    """サンプル十分(insufficient_sample=False)かつsharpe計算可能な候補の中から、
    シャープレシオ最大の閾値を選ぶ(ユーザー依頼「シャープレシオが最大となる
    期待値しきい値を探索する」)。該当が無ければNone。
    """
    candidates = [r for r in results if not r["insufficient_sample"] and r["sharpe"] is not None]
    if not candidates:
        return None
    return max(candidates, key=lambda r: r["sharpe"])


def evaluate_pdca_adoption(
    candidate: dict, baseline: dict, min_test_races: int = 20
) -> dict:
    """ml_pipeline/README.mdのPDCA採用基準のうち、本シミュレーターが担当する部分
    (最大payout除外ROIとシャープレシオの両方がベースラインを上回るか、
    最小サンプル数を満たすか)を機械的に判定する。リークチェック・確率校正チェックは
    別モジュール(time_series_split.assert_no_leak / compute_backtest_stats.calibration_bins)
    の担当であり、ここでは対象外(呼び出し側がPDCA全体として組み合わせること)。
    """
    reasons = []
    adopt = True

    if candidate["n_bets"] < min_test_races:
        adopt = False
        reasons.append(f"サンプル数不足: {candidate['n_bets']}件 < {min_test_races}件")

    if candidate["roi_excluding_max_payout"] is None or baseline["roi_excluding_max_payout"] is None:
        adopt = False
        reasons.append("外れ値除外ROIが計算不可(サンプル無し)")
    elif candidate["roi_excluding_max_payout"] <= baseline["roi_excluding_max_payout"]:
        adopt = False
        reasons.append(
            f"外れ値除外ROIが改善していない: "
            f"候補{candidate['roi_excluding_max_payout']:.1%} <= "
            f"現行{baseline['roi_excluding_max_payout']:.1%}"
        )

    if candidate["sharpe"] is None or baseline["sharpe"] is None:
        adopt = False
        reasons.append("シャープレシオが計算不可(サンプル無しまたは分散0)")
    elif candidate["sharpe"] <= baseline["sharpe"]:
        adopt = False
        reasons.append(
            f"シャープレシオが改善していない: 候補{candidate['sharpe']:.3f} <= 現行{baseline['sharpe']:.3f}"
        )

    if adopt:
        reasons.append("外れ値除外ROI・シャープレシオともに改善、サンプル数も十分")
    return {"adopt": adopt, "reasons": reasons}


if __name__ == "__main__":
    # 自己テスト1: market_implied_probabilitiesとの整合 + 閾値を上げると賭け件数が減ることを確認
    sample_rows = []
    import random
    rng = random.Random(42)
    for i in range(200):
        odds = rng.choice([1.5, 2.0, 3.0, 5.0, 10.0, 30.0])
        market_prob = market_implied_probabilities({"1": odds, "2": odds * 1.5})["1"]
        # モデルは市場よりやや強気(EVが時々プラスになるよう人工的に作る)
        model_prob = min(0.95, market_prob * rng.uniform(0.8, 1.6))
        won = rng.random() < market_prob  # 実際の勝敗は市場確率に従って生成(モデルの誤差を含む)
        sample_rows.append({
            "race_id": f"r{i}", "odds": odds, "model_prob": model_prob,
            "market_prob": market_prob, "won": won,
        })

    results = simulate_thresholds(sample_rows, thresholds=[-0.2, 0.0, 0.2, 0.5, 1.0], min_bets=5)
    n_bets_seq = [r["n_bets"] for r in results]
    assert n_bets_seq == sorted(n_bets_seq, reverse=True), (
        f"閾値を上げるほど賭け件数は単調減少するはず: {n_bets_seq}"
    )
    print("simulate_thresholds: 閾値を上げるほど賭け件数が単調減少することを確認")
    for r in results:
        print(f"  threshold={r['threshold']:+.1f}: n={r['n_bets']} roi={r['roi']} "
              f"sharpe={r['sharpe']} insufficient={r['insufficient_sample']}")

    # 自己テスト2: サンプル不足の閾値がinsufficient_sample=Trueになり、
    # select_best_thresholdの候補から正しく除外されることを確認
    tiny_results = simulate_thresholds(sample_rows, thresholds=[0.9, 1.0], min_bets=1000)
    assert all(r["insufficient_sample"] for r in tiny_results), (
        "min_bets=1000のような厳しい条件では全閾値がサンプル不足になるはず"
    )
    assert select_best_threshold(tiny_results) is None, (
        "サンプル不足の候補しかない場合、select_best_thresholdはNoneを返すべき"
    )
    print("select_best_threshold: サンプル不足の閾値を正しく除外(オーバーフィット対策)")

    best = select_best_threshold(results)
    assert best is not None, "通常のmin_bets=5では候補が見つかるはず"
    print(f"シャープレシオ最大の閾値: {best['threshold']:+.1f} (sharpe={best['sharpe']:.3f})")

    # 自己テスト3: evaluate_pdca_adoption — ベースラインより明確に劣る候補はadopt=Falseになる
    baseline_stats = {"roi_excluding_max_payout": 0.95, "sharpe": 0.05, "n_bets": 100}
    worse_candidate = {"roi_excluding_max_payout": 0.80, "sharpe": -0.10, "n_bets": 100}
    verdict_worse = evaluate_pdca_adoption(worse_candidate, baseline_stats, min_test_races=20)
    assert verdict_worse["adopt"] is False
    print(f"PDCA採用判定(劣化ケース): adopt={verdict_worse['adopt']} reasons={verdict_worse['reasons']}")

    better_candidate = {"roi_excluding_max_payout": 1.05, "sharpe": 0.30, "n_bets": 100}
    verdict_better = evaluate_pdca_adoption(better_candidate, baseline_stats, min_test_races=20)
    assert verdict_better["adopt"] is True
    print(f"PDCA採用判定(改善ケース): adopt={verdict_better['adopt']} reasons={verdict_better['reasons']}")

    few_sample_candidate = {"roi_excluding_max_payout": 2.0, "sharpe": 1.0, "n_bets": 5}
    verdict_few = evaluate_pdca_adoption(few_sample_candidate, baseline_stats, min_test_races=20)
    assert verdict_few["adopt"] is False, (
        "回収率・シャープレシオが良くても最小サンプル数未満なら採用してはいけない"
        "(ウィナーズカース/過学習対策)"
    )
    print(f"PDCA採用判定(サンプル不足ケース): adopt={verdict_few['adopt']} reasons={verdict_few['reasons']}")

    print("ev_sharpe_simulator.py 自己テストすべてOK")
