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

from compute_backtest_stats import (  # noqa: E402
    paired_diff_confidence_interval,
    roi,
    roi_excluding_max_payout,
    sharpe_ratio,
)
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
    rows: list[dict], threshold: float, stake: int = 100, shrinkage: float = 0.0,
    max_odds: float | None = None,
) -> list[dict]:
    """rows: [{"race_id","odds","model_prob","market_prob","won"}, ...]
    EV(縮小推定後)が threshold 以上の行だけを「賭けた」ことにして払戻を計算する。
    max_odds(PDCA#8、2026-11-30追加): 単勝オッズがmax_oddsを超える行は賭け対象から
    除外する(大穴1発によるSTD暴発の構造的抑制)。Noneなら上限なし(従来動作)。
    """
    bets = []
    for r in rows:
        if max_odds is not None and r["odds"] > max_odds:
            continue
        used_prob = shrink_probability(r["model_prob"], r["market_prob"], shrinkage)
        ev = expected_value(used_prob, r["odds"])
        if ev >= threshold:
            payout = stake * r["odds"] if r["won"] else 0
            bets.append({"race_id": r["race_id"], "stake": stake, "payout": payout, "ev": ev,
                         "odds": r["odds"]})
    return bets


def simulate_thresholds(
    rows: list[dict],
    thresholds: list[float],
    stake: int = 100,
    shrinkage: float = 0.0,
    min_bets: int = 20,
    max_odds: float | None = None,
) -> list[dict]:
    """閾値ごとにROI・外れ値除外ROI・シャープレシオを計算する。
    min_bets未満のサンプルで出た「高回収率」は、オーバーフィットの温床として
    insufficient_sample=Trueでマークし、閾値探索(select_best_threshold)から除外する。
    """
    results = []
    for th in thresholds:
        bets = generate_bets_at_threshold(rows, th, stake=stake, shrinkage=shrinkage, max_odds=max_odds)
        n = len(bets)
        insufficient = n < min_bets
        sr = sharpe_ratio(bets) if n >= 2 else {"sharpe": None, "reliable": False,
                                                 "mean_return": None, "std_return": None}
        results.append({
            "threshold": th,
            "max_odds": max_odds,
            "n_bets": n,
            "insufficient_sample": insufficient,
            "roi": roi(bets) if n > 0 else None,
            "roi_excluding_max_payout": roi_excluding_max_payout(bets) if n > 0 else None,
            "mean_return": sr["mean_return"],
            "std_return": sr["std_return"],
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
    candidate: dict,
    baseline: dict,
    candidate_bets: list[dict],
    baseline_bets: list[dict],
    min_test_races: int = 20,
    max_calibration_error: float = 0.05,
    max_std_ratio: float = 2.0,
    min_ci_low: float = 0.0,
) -> dict:
    """ml_pipeline/README.mdのPDCA採用基準を機械的に判定する。

    2026-11-29改修の経緯: 本格PDCA #1で、シャープレシオ・外れ値除外ROIの「符号だけの改善」
    判定が、的中率6.3%・STD788%(ベースラインの6倍超)という典型的なウィナーズカース
    (data/backtest/kikuka_ev_lesson.md参照)をadopt=Trueと誤判定した。
    グリッド全体を見るとシャープレシオは-0.005〜+0.007の範囲でほぼノイズであり、
    「符号の改善」だけでは統計的に意味のある差を検出できていなかった。
    そこで以下の3つの追加ガードを導入する:

    1. ブートストラップ信頼区間(統計的有意性): candidate_bets/baseline_betsを
       race_idでペアリングし、compute_backtest_stats.paired_diff_confidence_intervalで
       回収率差の95%信頼区間を計算する。下限(ci_low)が0を超えていなければ、
       見かけ上の改善は統計的に有意ではないとみなし不採用にする
       (compute_backtest_stats.determine_tierと同じ考え方)。
    2. キャリブレーション誤差の上限: candidateの確率推定(shrinkage後)の
       キャリブレーション誤差(compute_backtest_stats.calibration_error)が
       max_calibration_errorを超える場合、確率推定自体が信用できないとして不採用にする。
    3. 標準偏差(STD)比の上限: candidateの標準偏差がbaselineのmax_std_ratio倍を超える場合、
       一発の大穴依存(ウィナーズカース)の可能性が高いとして不採用にする
       (今回の実例ではcandidate STD=788% vs baseline STD=124%で6.4倍、
       max_std_ratio=2.0なら明確に不採用になる設計)。

    リークチェックは別モジュール(time_series_split.assert_no_leak)の担当であり、
    ここでは対象外(呼び出し側がPDCA全体として組み合わせること)。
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

    cal_err = candidate.get("calibration_error")
    if cal_err is None:
        adopt = False
        reasons.append("キャリブレーション誤差が計算不可")
    elif cal_err > max_calibration_error:
        adopt = False
        reasons.append(
            f"キャリブレーション誤差が大きすぎる: {cal_err:.3f} > 上限{max_calibration_error:.3f}"
            "(確率推定自体が信用できない)"
        )

    cand_std = candidate.get("std_return")
    base_std = baseline.get("std_return")
    if cand_std is None or base_std is None or base_std == 0:
        adopt = False
        reasons.append("標準偏差(STD)が計算不可")
    elif cand_std / base_std > max_std_ratio:
        adopt = False
        reasons.append(
            f"標準偏差が現行の{max_std_ratio:.1f}倍を超えている: "
            f"候補STD={cand_std:.1%} vs 現行STD={base_std:.1%}(比={cand_std / base_std:.1f}倍)"
            "(一発の大穴依存=ウィナーズカースの疑い)"
        )

    pd = paired_diff_confidence_interval(candidate_bets, baseline_bets)
    if not pd["reliable"]:
        adopt = False
        reasons.append(f"信頼区間が計算不可(n={pd['n']}、ペアリングできるレースが少なすぎる)")
    elif pd["ci_low"] is None or pd["ci_low"] <= min_ci_low:
        adopt = False
        reasons.append(
            f"回収率差の95%信頼区間の下限が{min_ci_low:.1%}を超えていない"
            f"(ci_low={pd['ci_low']:+.1%}、統計的に有意な改善と言えない)"
        )

    if adopt:
        reasons.append(
            "外れ値除外ROI・シャープレシオの改善に加え、統計的有意性・キャリブレーション・"
            "STD比の全ガードを通過"
        )
    return {"adopt": adopt, "reasons": reasons, "confidence_interval": pd}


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

    # 自己テスト2b(PDCA#8): オッズ上限フィルタ。上限を下げるほど賭け件数は減らず増えず、
    # 賭けた全行のオッズが上限以下であること。上限Noneは従来動作と完全一致すること。
    base_bets = generate_bets_at_threshold(sample_rows, -0.2)
    capped = generate_bets_at_threshold(sample_rows, -0.2, max_odds=5.0)
    assert 0 < len(capped) < len(base_bets), (len(capped), len(base_bets))
    assert all(b["odds"] <= 5.0 for b in capped), "上限超過のオッズに賭けている"
    assert [b["race_id"] for b in generate_bets_at_threshold(sample_rows, -0.2, max_odds=None)] == \
        [b["race_id"] for b in base_bets], "max_odds=Noneは従来動作と一致するはず"
    print("generate_bets_at_threshold: オッズ上限フィルタ(max_odds)の動作を確認")

    best = select_best_threshold(results)
    assert best is not None, "通常のmin_bets=5では候補が見つかるはず"
    print(f"シャープレシオ最大の閾値: {best['threshold']:+.1f} (sharpe={best['sharpe']:.3f})")

    # 自己テスト3: evaluate_pdca_adoption(2026-11-29改修版、ブートストラップ信頼区間・
    # キャリブレーション誤差上限・STD比上限を追加)
    def _stats(bets, calibration_error=None):
        sr = sharpe_ratio(bets)
        return {
            "n_bets": len(bets),
            "roi_excluding_max_payout": roi_excluding_max_payout(bets) if bets else None,
            "sharpe": sr["sharpe"],
            "std_return": sr["std_return"],
            "calibration_error": calibration_error,
        }

    # ケースA: 劣化(既存ロジックの回帰): candidateがbaselineより明確に悪い
    baseline_bets_simple = [{"race_id": f"r{i}", "stake": 100, "payout": 90 if i % 2 == 0 else 70}
                             for i in range(25)]
    worse_bets = [{"race_id": f"r{i}", "stake": 100, "payout": 0} for i in range(25)]
    baseline_stats = _stats(baseline_bets_simple)
    worse_candidate = _stats(worse_bets, calibration_error=0.02)
    verdict_worse = evaluate_pdca_adoption(worse_candidate, baseline_stats, worse_bets, baseline_bets_simple)
    assert verdict_worse["adopt"] is False
    print(f"PDCA採用判定(劣化ケース): adopt={verdict_worse['adopt']} reasons={verdict_worse['reasons']}")

    # ケースB: 安定して改善(低分散・統計的に有意) → adopt=Trueになるべき
    better_bets = [{"race_id": f"r{i}", "stake": 100, "payout": 115 if i % 2 == 0 else 105}
                   for i in range(25)]
    better_candidate = _stats(better_bets, calibration_error=0.02)
    verdict_better = evaluate_pdca_adoption(better_candidate, baseline_stats, better_bets, baseline_bets_simple)
    assert verdict_better["adopt"] is True, verdict_better["reasons"]
    print(f"PDCA採用判定(安定改善ケース): adopt={verdict_better['adopt']} reasons={verdict_better['reasons']}")

    # ケースC: ウィナーズカース再現(本格PDCA#1の実例: 19戦全敗+1戦大穴的中でROI/シャープレシオは
    # 一見改善するが、STDが現行比で大きすぎる) → STD比ガードでadopt=Falseになるべき
    jackpot_bets = [{"race_id": f"r{i}", "stake": 100, "payout": 0} for i in range(24)]
    jackpot_bets.append({"race_id": "r24", "stake": 100, "payout": 3000})
    jackpot_candidate = _stats(jackpot_bets, calibration_error=0.02)
    verdict_jackpot = evaluate_pdca_adoption(jackpot_candidate, baseline_stats, jackpot_bets, baseline_bets_simple)
    assert verdict_jackpot["adopt"] is False, (
        f"的中率4%・大穴依存のウィナーズカースパターンは不採用になるべき: {verdict_jackpot}"
    )
    assert any("標準偏差" in r or "信頼区間" in r for r in verdict_jackpot["reasons"]), (
        f"STD比または信頼区間ガードで弾かれるべき: {verdict_jackpot['reasons']}"
    )
    print(f"PDCA採用判定(ウィナーズカース再現ケース): adopt={verdict_jackpot['adopt']} "
          f"reasons={verdict_jackpot['reasons']}")

    # ケースD: キャリブレーション誤差が大きすぎる(確率推定自体が信用できない) → adopt=Falseになるべき
    miscalibrated_candidate = _stats(better_bets, calibration_error=0.15)
    verdict_miscal = evaluate_pdca_adoption(
        miscalibrated_candidate, baseline_stats, better_bets, baseline_bets_simple,
        max_calibration_error=0.05,
    )
    assert verdict_miscal["adopt"] is False
    assert any("キャリブレーション" in r for r in verdict_miscal["reasons"])
    print(f"PDCA採用判定(キャリブレーション不良ケース): adopt={verdict_miscal['adopt']} "
          f"reasons={verdict_miscal['reasons']}")

    # ケースE: 最小サンプル数未満(既存ロジックの回帰)
    few_sample_bets = better_bets[:5]
    few_sample_candidate = _stats(few_sample_bets, calibration_error=0.02)
    verdict_few = evaluate_pdca_adoption(
        few_sample_candidate, baseline_stats, few_sample_bets, baseline_bets_simple, min_test_races=20
    )
    assert verdict_few["adopt"] is False, (
        "回収率・シャープレシオが良くても最小サンプル数未満なら採用してはいけない"
        "(ウィナーズカース/過学習対策)"
    )
    print(f"PDCA採用判定(サンプル不足ケース): adopt={verdict_few['adopt']} reasons={verdict_few['reasons']}")

    print("ev_sharpe_simulator.py 自己テストすべてOK")
