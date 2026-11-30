#!/usr/bin/env python3
"""run-pdca4: PDCA#4 — 3年分(2023〜2025)ウォークフォワード検証での4系統比較。

持ち主依頼(2026-11-29、2024年バックフィル完了後に自動実行):
  ①市場オフセット残差線形モデル(race_model.train_race_model_with_offset)
  ②LightGBM(市場logitオフセットあり)
  ③LightGBM(オフセットなし、素のLightGBM)
  ④ベースライン(1番人気単勝、run_pdca_full.favorite_baseline_bets)
を、evaluate_pdca_adoptionの厳格ガードレール(ブートストラップ信頼区間・
キャリブレーション誤差上限・STD比上限・外れ値除外ROI改善・シャープレシオ改善)で判定し、
全レース版・G3以上限定版の両方を出す。

設計方針:
- walk_forward_runner.run_walk_forwardで複数ウィンドウをウォークフォワード評価する
  (単一Train/Valid/Test分割ではなく、3年分を通じて繰り返し検証する)。
- G3限定版では、対象行(target)をG1/G2/G3に絞るが、特徴量の履歴(history)には
  全クラスの過去走を使う(walk_forward_runner.run_walk_forwardのfull_history引数、
  2026-11-29追加。馬の実力推移を条件戦時代も含めて見るため)。
- 直近重視の重み付け(recency_half_life_days)はPDCA#3までの基本設計(レジームシフト対応)
  をそのまま使う。半減期は1年(365日)とする(競馬の季節性・世代交代を考慮した妥当な既定値)。
- 4系統の比較は同じウィンドウ分割・同じtarget行集合で行うため、ベースラインの賭け列は
  どの候補のpooled結果からでも同じ内容になる(odds/market_prob/won/race_idはモデルに依らない)。

使い方:
    python3 run_pdca4.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from build_features import build_feature_matrix  # noqa: E402
from race_model import DEFAULT_FEATURE_COLUMNS  # noqa: E402
from time_series_split import walk_forward_windows  # noqa: E402
from walk_forward_runner import linear_offset_fit_predict  # noqa: E402
from lgb_model import lgb_fit_predict_no_offset, lgb_fit_predict_with_offset  # noqa: E402
from fetch_historical_results import RACE_CACHE_PATH, cache_to_feature_rows, load_json_cache  # noqa: E402
from run_grid_search import best_by_sharpe, format_table, run_grid_search  # noqa: E402
from ev_sharpe_simulator import evaluate_pdca_adoption, generate_bets_at_threshold  # noqa: E402
from compute_backtest_stats import roi, roi_excluding_max_payout, sharpe_ratio  # noqa: E402
from probability_model import market_implied_probabilities  # noqa: E402

RECENCY_HALF_LIFE_DAYS = 365.0
MIN_TRAIN_MONTHS = 18
TEST_MONTHS = 3
STEP_MONTHS = 3

MODEL_VARIANTS = {
    "①市場オフセット残差線形モデル": linear_offset_fit_predict,
    "②LightGBM(オフセットあり)": lgb_fit_predict_with_offset,
    "③LightGBM(オフセットなし)": lgb_fit_predict_no_offset,
}


def pooled_to_ev_rows(pooled: list[dict]) -> list[dict]:
    """run_walk_forwardのpooled結果(各行にmodel_prob付き)をEV評価用の行に変換する。
    市場内包確率はレース単位で再計算する(run_pdca_full.build_ev_rowsと同じロジック)。
    """
    by_race: dict[str, list[dict]] = {}
    for row in pooled:
        by_race.setdefault(row["race_id"], []).append(row)

    ev_rows = []
    for rid, rows in by_race.items():
        odds_map = {str(i): r["odds"] for i, r in enumerate(rows) if r.get("odds")}
        if not odds_map:
            continue
        market_probs = market_implied_probabilities(odds_map)
        for i, r in enumerate(rows):
            if r.get("odds") is None:
                continue
            ev_rows.append({
                "race_id": rid,
                "odds": r["odds"],
                "model_prob": float(r["model_prob"]),
                "market_prob": market_probs.get(str(i), 0.0),
                "won": bool(r["target_mod"]),
            })
    return ev_rows


def favorite_baseline_bets(ev_rows: list[dict], stake: int = 100) -> list[dict]:
    """run_pdca_full.favorite_baseline_betsと同一ロジック(1番人気=市場内包確率最大に賭ける)。"""
    by_race: dict[str, list[dict]] = {}
    for r in ev_rows:
        by_race.setdefault(r["race_id"], []).append(r)
    bets = []
    for rid, rows in by_race.items():
        fav = max(rows, key=lambda r: r["market_prob"])
        bets.append({"race_id": rid, "stake": stake, "payout": stake * fav["odds"] if fav["won"] else 0})
    return bets


def build_windows_once(rows: list[dict], full_history: list[dict]) -> list[dict]:
    """ウィンドウ分割+特徴量行列の構築を1回だけ行う(3モデル共通、重複計算を避ける
    ため。特徴量計算はモデルに依存しないので、run_walk_forwardをモデルごとに
    呼ぶと同じ特徴量行列を3回計算してしまう非効率を避ける、2026-11-29)。
    """
    windows = walk_forward_windows(rows, MIN_TRAIN_MONTHS, TEST_MONTHS, STEP_MONTHS)
    assert windows, "ウォークフォワード窓が1つも生成されなかった"

    built = []
    for w in windows:
        if not w["train"] or not w["test"]:
            continue
        train_matrix = build_feature_matrix(w["train"], history_pool=full_history, min_jockey_rides=5)
        test_matrix = build_feature_matrix(w["test"], history_pool=full_history, min_jockey_rides=5)
        built.append({
            "train_end": w["train_end"], "test_end": w["test_end"],
            "train_matrix": train_matrix, "test_matrix": test_matrix,
        })
    return built


def run_one_scope(rows: list[dict], full_history: list[dict], label: str, min_bets: int = 20) -> dict:
    """全レース版・G3以上限定版、それぞれで3モデル+ベースラインを評価する。

    min_bets(PDCA#5、2026-11-30追加): PDCA#4で全6系統がSTD比超過(ウィナーズカース疑い)
    で不採用になった根本原因が、極端に候補数の少ない閾値(例: n_bets=20〜59)を
    `best_by_sharpe`が選んでしまうことだったため、スコープの規模に応じて
    十分大きいmin_betsを渡せるようにした(PDCA_LOG.md参照)。
    """
    print(f"\n{'=' * 70}\n[{label}] 対象行数={len(rows)} レース数={len({r['race_id'] for r in rows})}\n{'=' * 70}")

    shrinkages = [0.3, 0.5, 0.7]
    thresholds = [-0.3, -0.2, -0.1, 0.0, 0.1, 0.2, 0.3, 0.5]

    print(f"\n[{label}] ウィンドウ分割+特徴量構築中(モデル共通、1回のみ)...")
    try:
        windows_built = build_windows_once(rows, full_history)
    except AssertionError as e:
        print(f"⚠️ [{label}] ウォークフォワード窓を構築できませんでした({e})。"
              f"対象レース数が少なすぎる、または期間がMIN_TRAIN_MONTHS({MIN_TRAIN_MONTHS}ヶ月)+"
              f"TEST_MONTHS({TEST_MONTHS}ヶ月)に対して短すぎる可能性があります。このスコープはスキップします。")
        return {"label": label, "models": {}, "skipped": True}
    print(f"[{label}] 窓数={len(windows_built)}")
    for wb in windows_built:
        print(f"  train_end={wb['train_end']} test_end={wb['test_end']} "
              f"n_train={len(wb['train_matrix'])} n_test={len(wb['test_matrix'])}")

    baseline_bets = None
    baseline_stats = None
    report = {"label": label, "models": {}}

    for model_name, fit_predict_fn in MODEL_VARIANTS.items():
        print(f"\n--- {model_name}: 学習・予測中 ---")
        pooled = []
        for wb in windows_built:
            proba_test = fit_predict_fn(
                wb["train_matrix"], wb["test_matrix"], DEFAULT_FEATURE_COLUMNS, RECENCY_HALF_LIFE_DAYS
            )
            for row, p in zip(wb["test_matrix"], proba_test):
                pooled.append({**row, "model_prob": float(p)})
        print(f"  プールTest行数={len(pooled)}")

        ev_rows = pooled_to_ev_rows(pooled)
        if not ev_rows:
            print("  ⚠️ EV評価用の行が0件(オッズ欠損等)。このモデルはスキップ。")
            report["models"][model_name] = {"adopt": False, "reasons": ["EV評価行が0件"]}
            continue

        if baseline_bets is None:
            baseline_bets = favorite_baseline_bets(ev_rows)
            baseline_sr = sharpe_ratio(baseline_bets)
            baseline_stats = {
                "roi": roi(baseline_bets) if baseline_bets else None,
                "roi_excluding_max_payout": roi_excluding_max_payout(baseline_bets) if baseline_bets else None,
                "sharpe": baseline_sr["sharpe"],
                "std_return": baseline_sr["std_return"],
                "n_bets": len(baseline_bets),
            }
            bw = sum(1 for b in baseline_bets if b["payout"] > 0)
            print(f"\n[{label}] ベースライン(1番人気単勝): n={len(baseline_bets)} "
                  f"的中数={bw}（的中率={bw/len(baseline_bets):.1%}）" if baseline_bets else "N/A")
            print(f"  ROI={baseline_stats['roi']:.1%}" if baseline_stats["roi"] is not None else "  ROI=N/A")
            print(f"  外れ値除外ROI={baseline_stats['roi_excluding_max_payout']:.1%}"
                  if baseline_stats["roi_excluding_max_payout"] is not None else "  外れ値除外ROI=N/A")
            print(f"  STD={baseline_stats['std_return']:.1%}  シャープ={baseline_stats['sharpe']:.4f}"
                  if baseline_sr["reliable"] else "  シャープ=N/A(信頼不可)")
            report["baseline"] = baseline_stats

        grid = run_grid_search(ev_rows, shrinkages, thresholds, stake=100, min_bets=min_bets)
        best = best_by_sharpe(grid)
        print(f"\n  [{model_name}] グリッド探索結果:\n" + "\n".join(
            "  " + line for line in format_table(grid).splitlines()
        ))

        if best is None:
            print(f"  [{model_name}] サンプル不足等により閾値選定不可")
            report["models"][model_name] = {"adopt": False, "reasons": ["閾値選定不可(insufficient_sample)"]}
            continue

        best_bets = generate_bets_at_threshold(ev_rows, best["threshold"], stake=100, shrinkage=best["shrinkage"])
        best_sr = sharpe_ratio(best_bets)
        n_wins = sum(1 for b in best_bets if b["payout"] > 0)
        print(f"\n  [{model_name}] 最良条件: shrinkage={best['shrinkage']} threshold={best['threshold']:+.2f}")
        print(f"    n_bets={best['n_bets']} 的中数={n_wins}（的中率={n_wins/best['n_bets']:.1%}）")
        print(f"    ROI={best['roi']:.1%}" if best['roi'] is not None else "    ROI=N/A")
        print(f"    外れ値除外ROI={best['roi_excluding_max_payout']:.1%}"
              if best['roi_excluding_max_payout'] is not None else "    外れ値除外ROI=N/A")
        print(f"    STD={best_sr['std_return']:.1%}  シャープ={best['sharpe']:.4f}  "
              f"キャリブレーション誤差={best['calibration_error']:.4f}"
              if best_sr["reliable"] and best['sharpe'] is not None else "    シャープ/STD=N/A")

        verdict = evaluate_pdca_adoption(best, baseline_stats, best_bets, baseline_bets, min_test_races=20)
        print(f"    採用判定: adopt={verdict['adopt']}")
        for reason in verdict["reasons"]:
            print(f"      - {reason}")
        ci = verdict["confidence_interval"]
        print(f"    回収率差95%CI: low={ci.get('ci_low')} high={ci.get('ci_high')} n={ci.get('n')}")

        report["models"][model_name] = {
            "adopt": verdict["adopt"], "reasons": verdict["reasons"],
            "roi": best["roi"], "roi_excluding_max_payout": best["roi_excluding_max_payout"],
            "sharpe": best["sharpe"], "std_return": best_sr["std_return"],
            "calibration_error": best["calibration_error"],
            "ci_low": ci.get("ci_low"), "ci_high": ci.get("ci_high"),
            "n_bets": best["n_bets"],
        }

    return report


def main() -> None:
    cache = load_json_cache(RACE_CACHE_PATH)
    rows_all = cache_to_feature_rows(cache)
    n_races_all = len({r["race_id"] for r in rows_all})
    print(f"[データ] historical_races.jsonより {len(rows_all)}行（{n_races_all}レース）を読み込み")

    years = sorted({r["race_date"][:4] for r in rows_all if r.get("race_date")})
    print(f"[データ] 対象年: {years}")

    report_all = run_one_scope(rows_all, full_history=rows_all, label="全レース版", min_bets=200)

    rows_g3plus = [r for r in rows_all if r.get("grade") in ("G1", "G2", "G3")]
    n_races_g3plus = len({r["race_id"] for r in rows_g3plus})
    print(f"\n[絞り込み] G3以上限定: {len(rows_g3plus)}行（{n_races_g3plus}レース）")
    if n_races_g3plus < 30:
        print("⚠️ G3以上のレース数が少なすぎるため(grade補完未実施の可能性)、G3限定版はスキップします。")
        report_g3plus = None
    else:
        report_g3plus = run_one_scope(rows_g3plus, full_history=rows_all, label="G3以上限定版", min_bets=40)

    print(f"\n{'=' * 70}\n[PDCA#4 総括]\n{'=' * 70}")
    for report in (report_all, report_g3plus):
        if report is None:
            continue
        print(f"\n--- {report['label']} ---")
        for model_name, m in report["models"].items():
            print(f"  {model_name}: adopt={m.get('adopt')}")


if __name__ == "__main__":
    main()
