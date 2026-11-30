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

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from build_features import build_feature_matrix  # noqa: E402
import race_model  # noqa: E402  (LABEL_KEYを学習時に切り替えるためモジュールとしてimport)
import build_features  # noqa: E402  (HISTORY_WIN_LABELを学習時に切り替えるためモジュールとしてimport)
from race_model import DEFAULT_FEATURE_COLUMNS  # noqa: E402
from label_fix import ensure_true_labels  # noqa: E402
from time_series_split import walk_forward_windows  # noqa: E402
from walk_forward_runner import linear_offset_fit_predict  # noqa: E402
from lgb_model import lgb_fit_predict_no_offset, lgb_fit_predict_with_offset  # noqa: E402
from fetch_historical_results import RACE_CACHE_PATH, cache_to_feature_rows, load_json_cache  # noqa: E402
from run_grid_search import best_by_sharpe, format_table, run_grid_search  # noqa: E402
from ev_sharpe_simulator import evaluate_pdca_adoption, generate_bets_at_threshold  # noqa: E402
from compute_backtest_stats import (  # noqa: E402
    calibration_bins, calibration_error, roi, roi_excluding_max_payout, sharpe_ratio,
)
from run_grid_search import best_by_sharpe, run_grid_search  # noqa: E402
from ev_sharpe_simulator import shrink_probability  # noqa: E402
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


# 評価の「勝ち」ラベル(PDCA#12): 既定は真の1着"target"。旧結果の再現にだけ"target_mod"(--eval-label mod)。
EVAL_LABEL_KEY = "target"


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
                "won": bool(r[EVAL_LABEL_KEY]),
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



# ── PDCA#8/#9: 予測キャッシュ(--cache-preds)+Valid側選定のオッズ上限フィルタ ──────────
# 各ウォークフォワード窓で、Trainを時系列末尾20%(Valid)とそれ以前(Fit)に分け、
#   Fitで学習→Valid予測(選定用) / Train全体で学習→Test予測(評価用)
# の2種類の予測をキャッシュに保存する。shrinkage・EV閾値・オッズ上限は
# 「窓k以前のValid予測のみ」(いずれも窓kのTestより前の期間)で選定し、窓kのTestへ
# 固定適用する(Testの結果は選定に一切使わない)。キャッシュがあれば再学習しない。
VALID_FRAC = 0.2
CACHE_DIR = Path(__file__).resolve().parent / ".cache"
FEATURE_SETS = {
    "base": [c for c in DEFAULT_FEATURE_COLUMNS if c != "pace_pressure_interaction"],  # PDCA#8
    "pdca9": list(DEFAULT_FEATURE_COLUMNS),  # PDCA#9(馬別交互作用特徴量を追加)
}
SHRINKAGES = [0.3, 0.5, 0.7]
THRESHOLDS = [-0.3, -0.2, -0.1, 0.0, 0.1, 0.2, 0.3, 0.5]
MAX_ODDS_CANDIDATES = [None, 20.0, 15.0, 10.0]  # 事前固定(Test結果を見て決めていない)
SELECT_MIN_BETS = {"全レース版": 100, "G3以上限定版": 15}  # Valid側選定の最小賭け数(事前固定)
_ROW_KEYS = ("race_id", "race_date", "odds", "model_prob", "target", "target_mod")


def split_fit_valid(train_matrix: list[dict], valid_frac: float = VALID_FRAC) -> tuple[list[dict], list[dict]]:
    """Trainを日付境界で時系列に分割する(Valid=末尾valid_frac。同一レースは同日なので分断されない)。"""
    dates = sorted(r["race_date"] for r in train_matrix)
    cut = dates[int(len(dates) * (1 - valid_frac))]
    fit = [r for r in train_matrix if r["race_date"] < cut]
    valid = [r for r in train_matrix if r["race_date"] >= cut]
    assert fit and valid, "Fit/Validのどちらかが空(Trainが小さすぎる)"
    assert max(r["race_date"] for r in fit) < min(r["race_date"] for r in valid), "Fit/Validが時系列で重なっている"
    return fit, valid


def _slim(rows: list[dict], proba) -> list[dict]:
    return [{**{k: r.get(k) for k in _ROW_KEYS}, "model_prob": float(p)} for r, p in zip(rows, proba)]


def compute_preds_for_scope(rows, full_history, feature_cols, label) -> dict | None:
    try:
        windows_built = build_windows_once(rows, full_history)
    except AssertionError as e:
        print(f"[{label}] 窓を構築できずスキップ: {e}")
        return None
    out = {"windows": [{"train_end": w["train_end"], "test_end": w["test_end"]} for w in windows_built], "models": {}}
    for model_name, fn in MODEL_VARIANTS.items():
        per_window = []
        for wb in windows_built:
            fit, valid = split_fit_valid(wb["train_matrix"])
            p_valid = fn(fit, valid, feature_cols, RECENCY_HALF_LIFE_DAYS)
            p_test = fn(wb["train_matrix"], wb["test_matrix"], feature_cols, RECENCY_HALF_LIFE_DAYS)
            per_window.append({"valid": _slim(valid, p_valid), "test": _slim(wb["test_matrix"], p_test)})
        out["models"][model_name] = per_window
        print(f"[{label}] {model_name}: 学習・予測完了({len(per_window)}窓)", flush=True)
    return out


LABEL_TO_KEY = {"win": "target", "mod": "target_mod"}  # 学習ラベル: 真の1着 / 旧(タイム差0.0秒も勝ち)


def preds_cache_path(tag: str, label: str = "win", hist: str = "mod") -> Path:
    """学習ラベル・履歴ラベル別のキャッシュパス(関数の既定hist="mod"は後方互換。CLIの既定は--hist-label win)。
    旧(学習=mod・履歴=mod)は従来のpreds_<tag>.json、
    学習=win・履歴=modはpreds_<tag>_win.json(PDCA#12のC)、履歴=winは末尾に`_hwin`(PDCA#13)。"""
    stem = f"preds_{tag}" + ("" if label == "mod" else f"_{label}") + ("_hwin" if hist == "win" else "")
    return CACHE_DIR / f"{stem}.json"


def load_or_build_cache(tag: str, refresh: bool, label: str = "win", hist: str = "mod") -> dict:
    path = preds_cache_path(tag, label, hist)
    feature_cols = FEATURE_SETS[tag]
    if path.exists() and not refresh:
        cache = json.loads(path.read_text(encoding="utf-8"))
        assert cache["meta"]["feature_cols"] == feature_cols, "キャッシュの特徴量列が現在の設定と不一致(--refreshで再生成)"
        assert cache["meta"].get("label", "mod") == label, "キャッシュの学習ラベルが指定と不一致"
        assert cache["meta"].get("history_label", "mod") == hist, "キャッシュの履歴ラベル(過去勝率の定義)が指定と不一致"
        print(f"[キャッシュ] {path.name} を読み込み(再学習なし、学習ラベル={label}、履歴ラベル={hist})")
        if EVAL_LABEL_KEY == "target":  # 旧キャッシュには真の1着が無いので紐付けて付与(不一致レースは除外して報告)
            st = ensure_true_labels(cache, load_json_cache(RACE_CACHE_PATH))
            if not st["skipped"] or st["dropped"]:
                print(f"[ラベル是正] 真の1着を付与: レース{st['races']}、成功{st['mapped']}、不一致除外{st['dropped']}")
        return cache
    prev_key, prev_hist = race_model.LABEL_KEY, build_features.HISTORY_WIN_LABEL
    race_model.LABEL_KEY = LABEL_TO_KEY[label]  # 学習ラベルを切り替えて学習(終了後に必ず戻す)
    build_features.HISTORY_WIN_LABEL = LABEL_TO_KEY[hist]  # 履歴の勝ち定義(過去勝率系特徴量)も同様
    try:
        return _build_cache(tag, feature_cols, label, hist, path)
    finally:
        race_model.LABEL_KEY, build_features.HISTORY_WIN_LABEL = prev_key, prev_hist


def _cache_meta(tag: str, feature_cols: list[str], label: str, hist: str = "mod") -> dict:
    return {"tag": tag, "feature_cols": feature_cols, "valid_frac": VALID_FRAC,
            "half_life": RECENCY_HALF_LIFE_DAYS, "label": label, "history_label": hist}


def _build_cache(tag: str, feature_cols: list[str], label: str, hist: str, path: Path) -> dict:
    t0 = time.time()
    rows_all = cache_to_feature_rows(load_json_cache(RACE_CACHE_PATH))
    rows_g3 = [r for r in rows_all if r.get("grade") in ("G1", "G2", "G3")]
    scopes = {}
    for scope_label, rows in (("全レース版", rows_all), ("G3以上限定版", rows_g3)):  # 引数labelを上書きしないこと(PDCA#12で混入したバグ)
        res = compute_preds_for_scope(rows, rows_all, feature_cols, scope_label)
        if res is not None:
            scopes[scope_label] = res
    cache = {"meta": _cache_meta(tag, feature_cols, label, hist), "scopes": scopes}
    path.write_text(json.dumps(cache, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"[キャッシュ] {path.name} を保存({time.time() - t0:.0f}秒)")
    return cache


def evaluate_cached_model(windows: list[dict], caps: list, min_bets_valid: int, ev_filter=None) -> dict:
    """窓ごとにValid(窓k以前、レース毎に最新窓の予測)で条件選定→窓kのTestへ固定適用。"""
    bets_all, test_ev_all, cal_input, chosen = [], [], [], []
    latest_valid: dict[str, list[dict]] = {}
    for k, w in enumerate(windows):
        by_race: dict[str, list[dict]] = {}
        for r in w["valid"]:
            by_race.setdefault(r["race_id"], []).append(r)
        latest_valid.update(by_race)  # 同じレースは新しい窓の予測で置換
        valid_rows = [r for rs in latest_valid.values() for r in rs]
        ev_valid = pooled_to_ev_rows(valid_rows)
        ev_test = pooled_to_ev_rows(w["test"])
        if ev_filter is not None:  # PDCA#10: 行単位の事前フィルタ(オッズ乖離・最低オッズ)。Valid/Test同一条件
            ev_valid = [r for r in ev_valid if ev_filter(r)]
            ev_test = [r for r in ev_test if ev_filter(r)]
        test_ev_all.extend(ev_test)
        if not ev_valid:
            chosen.append(None)
            continue
        best = best_by_sharpe(run_grid_search(ev_valid, SHRINKAGES, THRESHOLDS, stake=100,
                                              min_bets=min_bets_valid, max_odds_list=caps))
        if best is None:
            chosen.append(None)
            continue
        chosen.append((best["shrinkage"], best["threshold"], best["max_odds"]))
        bets_all.extend(generate_bets_at_threshold(ev_test, best["threshold"], stake=100,
                                                   shrinkage=best["shrinkage"], max_odds=best["max_odds"]))
        cal_input.extend({"predicted_prob": shrink_probability(r["model_prob"], r["market_prob"], best["shrinkage"]),
                          "won": r["won"]} for r in ev_test)
    return {"bets": bets_all, "test_ev": test_ev_all, "cal_input": cal_input, "chosen": chosen}


def evaluate_from_cache(cache: dict) -> list[dict]:
    table = []
    for label, scope in cache["scopes"].items():
        baseline_bets = None
        for model_name, windows_pred in scope["models"].items():
            windows = [{"valid": wp["valid"], "test": wp["test"]} for wp in windows_pred]
            for variant, caps in (("上限なし", [None]), ("オッズ上限Valid選定", MAX_ODDS_CANDIDATES)):
                res = evaluate_cached_model(windows, caps, SELECT_MIN_BETS[label])
                if baseline_bets is None:
                    baseline_bets = favorite_baseline_bets(res["test_ev"])
                    b_sr = sharpe_ratio(baseline_bets)
                    baseline_stats = {
                        "roi": roi(baseline_bets), "roi_excluding_max_payout": roi_excluding_max_payout(baseline_bets),
                        "sharpe": b_sr["sharpe"], "std_return": b_sr["std_return"], "n_bets": len(baseline_bets),
                    }
                    table.append({"scope": label, "model": "ベースライン(1番人気)", "variant": "-",
                                  "n_bets": len(baseline_bets), "hit": sum(b["payout"] > 0 for b in baseline_bets) / len(baseline_bets),
                                  "roi": baseline_stats["roi"], "roi_ex": baseline_stats["roi_excluding_max_payout"],
                                  "std_ratio": 1.0, "ci_low": None, "ci_high": None, "cal": None,
                                  "sharpe": baseline_stats["sharpe"], "adopt": None, "caps": ""})
                bets = res["bets"]
                if len(bets) < 2:
                    table.append({"scope": label, "model": model_name, "variant": variant, "n_bets": len(bets),
                                  "adopt": False, "reason": "賭け数不足"})
                    continue
                sr = sharpe_ratio(bets)
                cal = calibration_error(calibration_bins(res["cal_input"], n_bins=5)) if res["cal_input"] else None
                cand = {"roi": roi(bets), "roi_excluding_max_payout": roi_excluding_max_payout(bets),
                        "sharpe": sr["sharpe"], "std_return": sr["std_return"], "n_bets": len(bets),
                        "calibration_error": cal}
                verdict = evaluate_pdca_adoption(cand, baseline_stats, bets, baseline_bets, min_test_races=20)
                ci = verdict["confidence_interval"]
                table.append({
                    "scope": label, "model": model_name, "variant": variant, "n_bets": len(bets),
                    "hit": sum(b["payout"] > 0 for b in bets) / len(bets), "roi": cand["roi"],
                    "roi_ex": cand["roi_excluding_max_payout"],
                    "std_ratio": (sr["std_return"] / baseline_stats["std_return"]) if sr["std_return"] and baseline_stats["std_return"] else None,
                    "ci_low": ci.get("ci_low"), "ci_high": ci.get("ci_high"), "cal": cal, "sharpe": sr["sharpe"],
                    "adopt": verdict["adopt"], "caps": ",".join("-" if c is None else (str(c[2]) if c[2] is not None else "-") for c in res["chosen"]),
                    "reasons": verdict["reasons"],
                })
    return table


def print_table(tag: str, table: list[dict]) -> None:
    def f(x, pct=False, nd=3):
        return "N/A" if x is None else (f"{x:.1%}" if pct else f"{x:.{nd}f}")
    print(f"\n### 結果表 tag={tag}")
    print("| スコープ | モデル | 方式 | n_bets | 的中率 | ROI | 外れ値除外ROI | STD比 | 95%CI | 較正誤差 | シャープ | 採用 | 選定上限(窓順) |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for t in table:
        if "reason" in t:
            print(f"| {t['scope']} | {t['model']} | {t['variant']} | {t['n_bets']} | - | - | - | - | - | - | - | False({t['reason']}) | |")
            continue
        ci = "-" if t["ci_low"] is None else f"[{t['ci_low']:+.1%}, {t['ci_high']:+.1%}]"
        print(f"| {t['scope']} | {t['model']} | {t['variant']} | {t['n_bets']} | {f(t['hit'], True)} | {f(t['roi'], True)} | "
              f"{f(t['roi_ex'], True)} | {f(t['std_ratio'], nd=1)}x | {ci} | {f(t['cal'], nd=4)} | {f(t['sharpe'], nd=4)} | {t['adopt']} | {t['caps']} |")


def selftest() -> None:
    """PDCA#12: 評価ラベル・キャッシュパス・学習ラベル定義の配線テスト(ネットワーク・学習不要)。"""
    global EVAL_LABEL_KEY
    pooled = [
        {"race_id": "R", "odds": 2.0, "model_prob": 0.5, "target": 1, "target_mod": 1},
        {"race_id": "R", "odds": 3.0, "model_prob": 0.3, "target": 0, "target_mod": 1},  # ハナ差の2着
        {"race_id": "R", "odds": 9.0, "model_prob": 0.2, "target": 0, "target_mod": 0},
    ]
    saved = EVAL_LABEL_KEY
    try:
        EVAL_LABEL_KEY = "target"
        assert [r["won"] for r in pooled_to_ev_rows(pooled)] == [True, False, False], "既定は真の1着で評価"
        EVAL_LABEL_KEY = "target_mod"
        assert [r["won"] for r in pooled_to_ev_rows(pooled)] == [True, True, False], "旧評価の再現"
    finally:
        EVAL_LABEL_KEY = saved
    assert EVAL_LABEL_KEY == "target" and race_model.LABEL_KEY == "target"
    assert LABEL_TO_KEY == {"win": "target", "mod": "target_mod"}
    assert preds_cache_path("pdca9", "mod").name == "preds_pdca9.json", "旧ラベルのキャッシュ名は従来のまま"
    assert preds_cache_path("pdca9", "win").name == "preds_pdca9_win.json"
    # PDCA#13: 履歴ラベル別のキャッシュ名(既存の上記assertは不変。関数の既定hist="mod"は後方互換)
    assert preds_cache_path("pdca9", "win", "mod").name == "preds_pdca9_win.json", "PDCA#12のCのキャッシュ名"
    assert preds_cache_path("pdca9", "win", "win").name == "preds_pdca9_win_hwin.json", "PDCA#13のD(履歴ラベル=真の1着)"
    assert preds_cache_path("pdca9", "mod", "win").name == "preds_pdca9_hwin.json"
    assert _cache_meta("pdca9", ["a"], "win", "win")["history_label"] == "win"
    assert build_features.HISTORY_WIN_LABEL == "target", "履歴の勝ち定義の既定は真の1着"
    assert "target" in _ROW_KEYS and "target_mod" in _ROW_KEYS
    assert _cache_meta("pdca9", ["a"], "win")["label"] == "win" and _cache_meta("pdca9", ["a"], "mod")["label"] == "mod"
    import inspect
    src = inspect.getsource(_build_cache)
    assert "for label," not in src and "for label in" not in src, "_build_cacheのループ変数が引数labelを上書きしてはならない"
    print("run_pdca4.py 自己テストOK(評価ラベル切替・キャッシュパス・既定=真の1着)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-preds", action="store_true",
                        help="予測キャッシュ(.cache/preds_<tag>.json)を使う/無ければ作る。Valid側選定のオッズ上限評価を実行")
    parser.add_argument("--features", choices=sorted(FEATURE_SETS), default="pdca9")
    parser.add_argument("--refresh", action="store_true", help="キャッシュを無視して再学習・上書き")
    parser.add_argument("--selftest", action="store_true", help="ラベル切替・キャッシュパスの自己テスト(キャッシュ不要)")
    parser.add_argument("--label", choices=sorted(LABEL_TO_KEY), default="win",
                        help="学習ラベル: win=真の1着(既定、PDCA#12〜) / mod=旧target_mod(#4〜#11の再現用)")
    parser.add_argument("--hist-label", choices=sorted(LABEL_TO_KEY), default="win",
                        help="履歴特徴量(過去勝率系)の勝ち定義: win=真の1着(既定、PDCA#13〜) / mod=旧(#12までの再現用)")
    parser.add_argument("--eval-label", choices=sorted(LABEL_TO_KEY), default="win",
                        help="評価の勝ちラベル: win=真の1着(既定) / mod=旧(#4〜#11の報告値の再現用)")
    args = parser.parse_args()
    if args.selftest:
        selftest()
        return
    global EVAL_LABEL_KEY
    EVAL_LABEL_KEY = LABEL_TO_KEY[args.eval_label]
    race_model.LABEL_KEY = LABEL_TO_KEY[args.label]
    build_features.HISTORY_WIN_LABEL = LABEL_TO_KEY[args.hist_label]
    if args.cache_preds:
        cache = load_or_build_cache(args.features, args.refresh, args.label, args.hist_label)
        print_table(args.features, evaluate_from_cache(cache))
        return
    print("[注意] --cache-preds無しの従来経路(run_one_scope)は、閾値選定をTest予測で行う探索的診断です"
          "(PDCA#4〜#7由来、PDCA_LOG参照)。条件選定をValid側に限定した評価は --cache-preds を使うこと。")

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
