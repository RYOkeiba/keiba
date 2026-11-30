#!/usr/bin/env python3
"""run-grid-search: shrinkage × EV閾値のグリッド探索を自動化する比較実験ランナー。

設計方針(持ち主依頼「比較実験ランナー」、2026-11-29):
shrinkage(市場内包確率への縮小度、ev_sharpe_simulator.pyのshrink_probability参照)と
EV閾値の全組み合わせについて、以下を一括で出力する:
- キャリブレーション誤差(scripts/compute_backtest_stats.calibration_error、
  使用後確率(used_prob)が実際の勝率とどれだけズレているか。shrinkageのみに依存し、
  閾値には依存しない値になる)
- ROI・外れ値(最大payout1本)除外ROI・シャープレシオ(閾値ごとに変わる、
  ev_sharpe_simulator.simulate_thresholdsをそのまま使う)

数値計算はすべてscripts/・ev_sharpe_simulator.py側の既存関数を呼ぶだけで、
本ファイル独自の計算ロジックは持たない(「数値の正はscripts/側」の原則を維持)。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from ev_sharpe_simulator import shrink_probability, simulate_thresholds  # noqa: E402
from compute_backtest_stats import calibration_bins, calibration_error  # noqa: E402


def run_grid_search(
    ev_rows: list[dict],
    shrinkages: list[float],
    thresholds: list[float],
    stake: int = 100,
    min_bets: int = 20,
    max_odds_list: list[float | None] | None = None,
) -> list[dict]:
    """max_odds_list(PDCA#8): 単勝オッズ上限の候補(Noneは上限なし)。省略時は[None]で
    従来動作と同一(結果行数もshrinkage×thresholdのまま)。
    ev_rows: [{"race_id","odds","model_prob","market_prob","won"}, ...]
    shrinkageごとに1回だけキャリブレーション誤差を計算し(閾値に依存しないため)、
    閾値ごとにROI・シャープレシオ等をsimulate_thresholdsで計算する。
    """
    results = []
    for shrinkage in shrinkages:
        cal_input = [
            {"predicted_prob": shrink_probability(r["model_prob"], r["market_prob"], shrinkage),
             "won": r["won"]}
            for r in ev_rows
        ]
        cal_err = calibration_error(calibration_bins(cal_input, n_bins=5))

        for cap in (max_odds_list if max_odds_list is not None else [None]):
            threshold_results = simulate_thresholds(
                ev_rows, thresholds, stake=stake, shrinkage=shrinkage, min_bets=min_bets,
                max_odds=cap,
            )
            for tr in threshold_results:
                results.append({"shrinkage": shrinkage, "calibration_error": cal_err, **tr})
    return results


def best_by_sharpe(results: list[dict]) -> dict | None:
    """サンプル十分・シャープレシオ計算可能な候補の中からシャープレシオ最大の組を選ぶ
    (ev_sharpe_simulator.select_best_thresholdのshrinkage込み版)。"""
    candidates = [r for r in results if not r["insufficient_sample"] and r["sharpe"] is not None]
    if not candidates:
        return None
    return max(candidates, key=lambda r: r["sharpe"])


def format_table(results: list[dict]) -> str:
    """レポート用の簡易テキスト表。"""
    header = (f"{'shrinkage':>9} {'threshold':>9} {'n':>5} {'cal_err':>8} "
              f"{'roi':>8} {'roi_ex_max':>10} {'sharpe':>8} {'insuff':>6}")
    lines = [header, "-" * len(header)]
    for r in results:
        def fmt(x, pct=False):
            if x is None:
                return "N/A"
            return f"{x:.1%}" if pct else f"{x:.3f}"
        lines.append(
            f"{r['shrinkage']:>9.2f} {r['threshold']:>+9.2f} {r['n_bets']:>5d} "
            f"{fmt(r['calibration_error']):>8} {fmt(r['roi'], pct=True):>8} "
            f"{fmt(r['roi_excluding_max_payout'], pct=True):>10} {fmt(r['sharpe']):>8} "
            f"{'yes' if r['insufficient_sample'] else 'no':>6}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    import random

    rng = random.Random(7)
    ev_rows = []
    for i in range(300):
        odds = rng.choice([1.5, 2.0, 3.0, 5.0, 10.0, 20.0])
        market_prob = 1.0 / odds / 1.2  # 控除率20%分を雑に反映した簡易市場確率
        model_prob = min(0.95, max(0.01, market_prob * rng.uniform(0.7, 1.4)))
        won = rng.random() < market_prob
        ev_rows.append({
            "race_id": f"r{i}", "odds": odds, "model_prob": model_prob,
            "market_prob": market_prob, "won": won,
        })

    shrinkages = [0.3, 0.5, 0.7]
    thresholds = [-0.2, 0.0, 0.2]
    results = run_grid_search(ev_rows, shrinkages, thresholds, min_bets=5)

    assert len(results) == len(shrinkages) * len(thresholds), (
        f"shrinkage×thresholdの全組み合わせ数と一致するはず: {len(results)}"
    )
    print(f"run_grid_search: {len(shrinkages)}×{len(thresholds)}={len(results)}通りを生成")

    # 同じshrinkage内ではcalibration_errorが閾値に依らず一定のはず(確率推定自体は
    # shrinkageだけで決まり、閾値は「どれを買うか」のフィルタに過ぎないため)
    for shrinkage in shrinkages:
        errs = {r["calibration_error"] for r in results if r["shrinkage"] == shrinkage}
        assert len(errs) == 1, f"shrinkage={shrinkage}内でcalibration_errorが閾値ごとに変わっている: {errs}"
    print("calibration_error: 同一shrinkage内では閾値に依らず一定であることを確認")

    best = best_by_sharpe(results)
    assert best is not None
    print(f"best_by_sharpe: shrinkage={best['shrinkage']}, threshold={best['threshold']:+.2f}, "
          f"sharpe={best['sharpe']:.3f}")

    table = format_table(results)
    assert "shrinkage" in table and "sharpe" in table
    print("\n" + table)

    # サンプル不足条件(min_bets=1000)ではinsufficient_sample=Trueになり、best_by_sharpeがNoneになるはず
    tiny = run_grid_search(ev_rows, shrinkages, thresholds, min_bets=1000)
    assert all(r["insufficient_sample"] for r in tiny)
    assert best_by_sharpe(tiny) is None
    print("\nサンプル不足時はbest_by_sharpeがNoneを返すことを確認(オーバーフィット対策)")

    caps = [None, 10.0, 5.0]
    res_cap = run_grid_search(ev_rows, shrinkages, thresholds, min_bets=5, max_odds_list=caps)
    assert len(res_cap) == len(shrinkages) * len(thresholds) * len(caps), len(res_cap)
    assert {r["max_odds"] for r in res_cap} == set(caps)
    print(f"run_grid_search: max_odds_list指定で{len(res_cap)}通り(shrinkage×threshold×上限)を生成")

    print("\nrun_grid_search.py 自己テストすべてOK")
