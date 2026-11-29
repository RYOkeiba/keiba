#!/usr/bin/env python3
"""run-pdca-cycle: 実データでTrain/Valid/Test分割→学習→EV/シャープレシオ評価を実行する。

現時点のデータソース(2026-11-29、初回実行):
`data/backtest/kikuka_cache.json`(2007〜2025年の菊花賞、人気上位10頭、実データ・
既にリポジトリに存在する・外部監査済みのキャッシュ)を使う。

⚠️ これは**本番の大規模バックフィル(ml_pipeline/.cache/historical_races.json、
別途バックグラウンドで実行中)とは別の、小規模な実データブートストラップ**である。
19年×10頭=190行程度しかなく、以下の点で簡略化していることを明記する:
- race_dateは「その年の10月1日」で近似(菊花賞は1年に1回だけなので、年単位の
  時系列分割には影響しないが、月日単位の精度はない)
- 枠番・騎手ID・調教師IDは元データに無いため使わない(course_idは菊花賞が
  常に京都芝3000mで固定のため定数として設定)
- 同着考慮のtime_diff_secが元データに無いため、target_mod=targetとして扱う
  (同着が無かった前提。過去19年の菊花賞で同着は記録上無い)
このスクリプトの結果は「ml_pipelineのEV/シャープレシオ評価の仕組みが実データで
動作することの確認」であり、優位性の証拠ではない(ml_pipeline/README.md参照)。
数万件規模の本バックフィルが完了した後、同じ仕組みで本格的なPDCAサイクルを実行する。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from build_features import build_feature_matrix  # noqa: E402
from race_model import DEFAULT_FEATURE_COLUMNS, feature_importance, predict_proba, train_race_model, vectorize  # noqa: E402
from time_series_split import assert_no_leak, train_valid_test_split  # noqa: E402
from ev_sharpe_simulator import evaluate_pdca_adoption  # noqa: E402
from probability_model import market_implied_probabilities  # noqa: E402
from compute_backtest_stats import calibration_bins  # noqa: E402

KIKUKA_CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "backtest" / "kikuka_cache.json"


def load_kikuka_as_rows() -> list[dict]:
    """kikuka_cache.jsonをbuild_features.pyの行スキーマへ変換する(ブートストラップ用アダプタ)。"""
    cache = json.loads(KIKUKA_CACHE_PATH.read_text(encoding="utf-8"))
    rows = []
    for year, entry in cache.items():
        race_id = entry["race_id"]
        race_date = f"{year}-10-01"  # 年単位の近似(docstring参照)
        for h in entry["field_topN"]:
            if not h.get("horse_id"):
                continue
            rank_text = h.get("rank", "")
            finish_position = int(rank_text) if str(rank_text).isdigit() else None
            rows.append({
                "race_id": race_id,
                "race_date": race_date,
                "horse_id": h["horse_id"],
                "umaban": None,
                "jockey_id": "unknown",
                "trainer_id": "unknown",
                "draw": None,
                "course_id": "京都_turf_3000",  # 菊花賞は常に京都芝3000m
                "surface": "turf",
                "distance_m": 3000,
                "odds": h.get("odds"),
                "popularity": h.get("ninki"),
                "finish_position": finish_position,
                "time_diff_sec": None,  # 元データに無い(docstring参照、同着は過去19年記録無し)
                "body_weight_diff": None,
            })
    return rows


def main() -> None:
    rows = load_kikuka_as_rows()
    n_races = len({r["race_id"] for r in rows})
    print(f"[データ] kikuka_cache.jsonより {len(rows)}行（{n_races}レース、"
          f"2007〜2025年）を実データとして読み込み")

    # 時系列3分割: Train=2007-2017(11年)/Valid=2018-2020(3年)/Test=2021-2025(5年)
    split = train_valid_test_split(rows, valid_start="2018-01-01", test_start="2021-01-01")
    assert_no_leak(split)
    print(f"[分割] Train={len(split['train'])}行 / Valid={len(split['valid'])}行 / "
          f"Test={len(split['test'])}行（リークチェックOK）")

    train_matrix = build_feature_matrix(split["train"], history_pool=rows, min_jockey_rides=1)
    valid_matrix = build_feature_matrix(split["valid"], history_pool=rows, min_jockey_rides=1)
    test_matrix = build_feature_matrix(split["test"], history_pool=rows, min_jockey_rides=1)

    # jockey_id/draw等が元データに無いため、実質的に効く特徴量はavg_finish_last3は
    # そもそもこのデータセットには過去走情報が無く(last3は別フィールドで未使用)、
    # n_past_racesも常に0になる。ここでは「パイプラインが実データで最後まで動くか」の
    # 確認が主目的であり、特徴量の豊富さは今回のブートストラップでは期待していない。
    feature_cols = DEFAULT_FEATURE_COLUMNS
    X_train, y_train, race_ids_train, fit_stats = vectorize(train_matrix, feature_cols)
    X_valid, y_valid, race_ids_valid, _ = vectorize(valid_matrix, feature_cols, fit_stats=fit_stats)
    X_test, y_test, race_ids_test, _ = vectorize(test_matrix, feature_cols, fit_stats=fit_stats)

    w = train_race_model(X_train, y_train, race_ids_train, l2=1.0, lr=0.2, n_iter=400)
    importance = feature_importance(w, feature_cols)
    print(f"[学習] Train {len(train_matrix)}行で学習完了。特徴量重要度(上位3): {importance[:3]}")

    proba_valid = predict_proba(X_valid, race_ids_valid, w)
    proba_test = predict_proba(X_test, race_ids_test, w)

    # キャリブレーション確認(Valid)
    cal_input = [{"predicted_prob": float(p), "won": bool(y)} for p, y in zip(proba_valid, y_valid)]
    cal = calibration_bins(cal_input, n_bins=3)
    print(f"[キャリブレーション(Valid)] {cal}")

    # EV/シャープレシオ評価用の行を作る(Test)。市場内包確率はレース単位で計算する必要があるため、
    # race_idごとにグルーピングしてmarket_implied_probabilitiesを呼ぶ。
    ev_rows = []
    by_race: dict[str, list[int]] = {}
    for i, rid in enumerate(race_ids_test):
        by_race.setdefault(rid, []).append(i)
    for rid, idxs in by_race.items():
        odds_map = {str(i): test_matrix[i]["odds"] for i in idxs if test_matrix[i]["odds"]}
        if not odds_map:
            continue
        market_probs = market_implied_probabilities(odds_map)
        for i in idxs:
            if test_matrix[i]["odds"] is None:
                continue
            ev_rows.append({
                "race_id": rid,
                "odds": test_matrix[i]["odds"],
                "model_prob": float(proba_test[i]),
                "market_prob": market_probs.get(str(i), 0.0),
                "won": bool(y_test[i]),
            })

    print(f"[EV/シャープレシオ評価] Test期間の賭け候補 {len(ev_rows)}件（{len(by_race)}レース）")
    from run_grid_search import best_by_sharpe, run_grid_search
    from ev_sharpe_simulator import generate_bets_at_threshold

    grid = run_grid_search(ev_rows, shrinkages=[0.3, 0.5, 0.7],
                            thresholds=[-0.3, -0.1, 0.0, 0.2, 0.5], stake=100, min_bets=5)
    for r in grid:
        print(f"  shrinkage={r['shrinkage']:.1f} threshold={r['threshold']:+.2f}: n={r['n_bets']} "
              f"roi={r['roi']} roi_ex_max={r['roi_excluding_max_payout']} "
              f"sharpe={r['sharpe']} insufficient={r['insufficient_sample']}")

    best = best_by_sharpe(grid)
    print(f"[採用判定用] シャープレシオ最大の候補: {best}")

    # 1番人気単勝ベースライン(ユーザー依頼・CLAUDE.mdの判定基準=1番人気単勝との比較)
    baseline_bets = [
        {"race_id": r["race_id"], "stake": 100, "payout": 100 * r["odds"] if r["won"] else 0}
        for r in ev_rows if r["market_prob"] == max(
            (x["market_prob"] for x in ev_rows if x["race_id"] == r["race_id"]), default=0
        )
    ]
    from compute_backtest_stats import roi, roi_excluding_max_payout, sharpe_ratio
    baseline_roi = roi(baseline_bets) if baseline_bets else None
    baseline_sr = sharpe_ratio(baseline_bets) if len(baseline_bets) >= 2 else {"sharpe": None, "std_return": None}
    print(f"[ベースライン=1番人気単勝] n={len(baseline_bets)} roi={baseline_roi} sharpe={baseline_sr['sharpe']}")

    if best and baseline_roi is not None:
        best_bets = generate_bets_at_threshold(ev_rows, best["threshold"], stake=100, shrinkage=best["shrinkage"])
        baseline_stats = {
            "roi_excluding_max_payout": roi_excluding_max_payout(baseline_bets),
            "sharpe": baseline_sr["sharpe"],
            "std_return": baseline_sr["std_return"],
            "n_bets": len(baseline_bets),
        }
        verdict = evaluate_pdca_adoption(best, baseline_stats, best_bets, baseline_bets, min_test_races=20)
        print(f"[PDCA採用判定] {verdict}")


if __name__ == "__main__":
    main()
