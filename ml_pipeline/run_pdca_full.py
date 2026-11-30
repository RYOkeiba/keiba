#!/usr/bin/env python3
"""run-pdca-full: 本バックフィル(historical_races.json)を使った本格PDCAサイクル。

厳格な時系列3分割(Train/Valid/Test)→学習→キャリブレーション確認→
shrinkage×EV閾値グリッド探索→1番人気単勝ベースラインとの比較→採用判定、
という一連を実データで実行し、持ち主への報告に必要な形式で出力する。

使い方:
    python3 run_pdca_full.py [valid_start] [test_start]
省略時は2025年の月次3分割(Train=1-8月/Valid=9-10月/Test=11-12月)を使う。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from build_features import build_feature_matrix  # noqa: E402
import race_model  # noqa: E402  (LABEL_KEYを実行時に参照するためモジュールとしてimport)
from race_model import (  # noqa: E402
    DEFAULT_FEATURE_COLUMNS,
    apply_temperature_scaling,
    feature_importance,
    fit_temperature_scaling,
    predict_proba,
    renormalize_within_race,
    train_race_model,
    vectorize,
)
from time_series_split import assert_no_leak, train_valid_test_split  # noqa: E402
from run_grid_search import best_by_sharpe, format_table, run_grid_search  # noqa: E402
from fetch_historical_results import RACE_CACHE_PATH, cache_to_feature_rows, load_json_cache  # noqa: E402
from probability_model import market_implied_probabilities  # noqa: E402
from compute_backtest_stats import calibration_bins, roi, roi_excluding_max_payout, sharpe_ratio  # noqa: E402


def build_ev_rows(matrix: list[dict], proba, race_ids: list[str]) -> list[dict]:
    """race_idごとに市場内包確率を計算し、EV評価用の行を作る。"""
    ev_rows = []
    by_race: dict[str, list[int]] = {}
    for i, rid in enumerate(race_ids):
        by_race.setdefault(rid, []).append(i)
    for rid, idxs in by_race.items():
        odds_map = {str(i): matrix[i]["odds"] for i in idxs if matrix[i].get("odds")}
        if not odds_map:
            continue
        market_probs = market_implied_probabilities(odds_map)
        for i in idxs:
            if matrix[i].get("odds") is None:
                continue
            ev_rows.append({
                "race_id": rid,
                "odds": matrix[i]["odds"],
                "model_prob": float(proba[i]),
                "market_prob": market_probs.get(str(i), 0.0),
                "won": bool(matrix[i][race_model.LABEL_KEY]),
            })
    return ev_rows


def favorite_baseline_bets(ev_rows: list[dict], stake: int = 100) -> list[dict]:
    """レースごとに市場内包確率最大(=1番人気)の馬に賭けたと仮定したベット列。"""
    by_race: dict[str, list[dict]] = {}
    for r in ev_rows:
        by_race.setdefault(r["race_id"], []).append(r)
    bets = []
    for rid, rows in by_race.items():
        fav = max(rows, key=lambda r: r["market_prob"])
        bets.append({"race_id": rid, "stake": stake, "payout": stake * fav["odds"] if fav["won"] else 0})
    return bets


def main() -> None:
    valid_start = sys.argv[1] if len(sys.argv) > 1 else "2025-09-01"
    test_start = sys.argv[2] if len(sys.argv) > 2 else "2025-11-01"
    grade_filter = sys.argv[3] if len(sys.argv) > 3 else None  # "G3PLUS" でG1/G2/G3限定

    cache = load_json_cache(RACE_CACHE_PATH)
    rows = cache_to_feature_rows(cache)
    n_races = len({r["race_id"] for r in rows})
    print(f"[データ] historical_races.jsonより {len(rows)}行（{n_races}レース）を読み込み")

    if grade_filter == "G3PLUS":
        before_n = len(rows)
        rows = [r for r in rows if r.get("grade") in ("G1", "G2", "G3")]
        n_races_filtered = len({r["race_id"] for r in rows})
        print(f"[絞り込み] G3以上限定: {before_n}行 → {len(rows)}行（{n_races_filtered}レース）")
        if not rows:
            print("⚠️ G3以上のレースが0件(等級データが無いキャッシュの可能性)。処理を中止します。")
            return

    split = train_valid_test_split(rows, valid_start=valid_start, test_start=test_start)
    assert_no_leak(split)
    print(f"[分割] valid_start={valid_start} test_start={test_start}")
    print(f"[分割] Train={len(split['train'])}行 / Valid={len(split['valid'])}行 / "
          f"Test={len(split['test'])}行（リークチェックOK）")

    # history_poolに全期間(rows)を渡す: Valid/Testの特徴量生成にもTrain期間の過去走を
    # 正しく使わせるため(build_features.pyの「性能・正確性上の注意」参照、日付フィルタで
    # リークは防がれる)
    train_matrix = build_feature_matrix(split["train"], history_pool=rows, min_jockey_rides=5)
    valid_matrix = build_feature_matrix(split["valid"], history_pool=rows, min_jockey_rides=5)
    test_matrix = build_feature_matrix(split["test"], history_pool=rows, min_jockey_rides=5)

    feature_cols = DEFAULT_FEATURE_COLUMNS
    X_train, y_train, race_ids_train, fit_stats = vectorize(train_matrix, feature_cols)
    X_valid, y_valid, race_ids_valid, _ = vectorize(valid_matrix, feature_cols, fit_stats=fit_stats)
    X_test, y_test, race_ids_test, _ = vectorize(test_matrix, feature_cols, fit_stats=fit_stats)

    w = train_race_model(X_train, y_train, race_ids_train, l2=5.0, lr=0.2, n_iter=400)
    importance = feature_importance(w, feature_cols)

    print("\n=== 特徴量重要度 Top10 ===")
    for r in importance[:10]:
        print(f"  {r['feature']:>28}: weight={r['weight']:+.4f}")

    proba_valid = predict_proba(X_valid, race_ids_valid, w)
    proba_test = predict_proba(X_test, race_ids_test, w)

    def _calibration_report(label, p, y):
        cal_input = [{"predicted_prob": float(pp), "won": bool(yy)} for pp, yy in zip(p, y)]
        cal = calibration_bins(cal_input, n_bins=5)
        print(f"\n=== キャリブレーション結果({label}、予測確率帯 vs 実勝率) ===")
        for b in cal:
            actual = f"{b['actual_win_rate']:.1%}" if b["actual_win_rate"] is not None else "N/A"
            print(f"  {b['predicted_range']:>8}  n={b['n']:>4}  実勝率={actual}")
        return cal

    _calibration_report("Valid、較正前", proba_valid, y_valid)

    # 確率較正(temperature scaling、2026-11-29追加): Valid側でパラメータを学習し、
    # Valid・Test双方に適用後、レース内で再正規化する(race_model.pyのdocstring参照)。
    temp_a, temp_b = fit_temperature_scaling(proba_valid, y_valid)
    proba_valid_calibrated = renormalize_within_race(
        apply_temperature_scaling(proba_valid, temp_a, temp_b), race_ids_valid
    )
    proba_test_calibrated = renormalize_within_race(
        apply_temperature_scaling(proba_test, temp_a, temp_b), race_ids_test
    )
    print(f"\n[確率較正] temperature scaling: a={temp_a:.3f} b={temp_b:.3f}"
          f"(a<1は較正前の過信を緩和する方向)")
    _calibration_report("Valid、較正後", proba_valid_calibrated, y_valid)

    ev_rows = build_ev_rows(test_matrix, proba_test_calibrated, race_ids_test)
    print(f"\n[EV評価] Test期間の賭け候補 {len(ev_rows)}件")

    shrinkages = [0.3, 0.5, 0.7]
    thresholds = [-0.3, -0.2, -0.1, 0.0, 0.1, 0.2, 0.3, 0.5]
    grid = run_grid_search(ev_rows, shrinkages, thresholds, stake=100, min_bets=20)
    best = best_by_sharpe(grid)

    print("\n=== グリッド全体(shrinkage×EV閾値) ===")
    print(format_table(grid))

    baseline_bets = favorite_baseline_bets(ev_rows)
    baseline_roi = roi(baseline_bets) if baseline_bets else None
    baseline_sr = sharpe_ratio(baseline_bets)

    print("\n=== 最良シャープレシオ条件(Test) ===")
    if best:
        from ev_sharpe_simulator import generate_bets_at_threshold
        best_bets = generate_bets_at_threshold(
            ev_rows, best["threshold"], stake=100, shrinkage=best["shrinkage"]
        )
        best_sr = sharpe_ratio(best_bets)
        n_wins = sum(1 for b in best_bets if b["payout"] > 0)
        print(f"  shrinkage={best['shrinkage']} threshold={best['threshold']:+.2f}")
        print(f"  賭け件数(n_bets)={best['n_bets']}  的中数={n_wins}（的中率={n_wins/best['n_bets']:.1%}）")
        print(f"  全体ROI={best['roi']:.1%}" if best['roi'] is not None else "  全体ROI=N/A")
        print(f"  外れ値除外ROI={best['roi_excluding_max_payout']:.1%}"
              if best['roi_excluding_max_payout'] is not None else "  外れ値除外ROI=N/A")
        print(f"  平均リターン率={best_sr['mean_return']:+.1%}  STD(標準偏差)={best_sr['std_return']:.1%}"
              if best_sr["reliable"] else "  平均リターン率/STD=N/A")
        print(f"  シャープレシオ={best['sharpe']:.4f}" if best['sharpe'] is not None else "  シャープレシオ=N/A")
        print(f"  キャリブレーション誤差(この縮小度での)={best['calibration_error']:.4f}")
    else:
        print("  サンプル不足等により選定不可(insufficient_sample)")

    baseline_wins = sum(1 for b in baseline_bets if b["payout"] > 0)
    print("\n=== ベースライン(1番人気単勝、Test) ===")
    print(f"  n={len(baseline_bets)} 的中数={baseline_wins}（的中率={baseline_wins/len(baseline_bets):.1%}）"
          if baseline_bets else "  N/A")
    print(f"  ROI={baseline_roi:.1%}" if baseline_roi is not None else "  ROI=N/A")
    if baseline_sr["reliable"]:
        print(f"  平均リターン率={baseline_sr['mean_return']:+.1%}  STD={baseline_sr['std_return']:.1%}  "
              f"シャープレシオ={baseline_sr['sharpe']:.4f}")
    else:
        print("  シャープレシオ=N/A(信頼不可)")

    if best and baseline_roi is not None:
        from ev_sharpe_simulator import evaluate_pdca_adoption
        baseline_stats = {
            "roi_excluding_max_payout": roi_excluding_max_payout(baseline_bets),
            "sharpe": baseline_sr["sharpe"],
            "std_return": baseline_sr["std_return"],
            "n_bets": len(baseline_bets),
        }
        verdict = evaluate_pdca_adoption(best, baseline_stats, best_bets, baseline_bets, min_test_races=20)
        print(f"\n=== PDCA採用判定 ===\n  adopt={verdict['adopt']}\n  reasons={verdict['reasons']}")


if __name__ == "__main__":
    main()
