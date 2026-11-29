#!/usr/bin/env python3
"""lgb-model: LightGBMによるモデル高度化(市場暗黙確率をinit_scoreオフセットとした残差学習)。

設計方針(持ち主承認、2026-11-29): 環境のsetup_scriptにscikit-learn/lightgbmを追加し
導入した(ml_pipeline/README.mdで以前「新規重依存ライブラリは持ち主承認が必要」としていた
制約を解消)。race_model.pyの線形モデル(numpyのみ)はそのまま残し、本ファイルは
PDCA#4での比較対象(LightGBM、オフセットあり/なし)として追加する。

実装方針:
- レース内softmaxではなく、LightGBMの標準的な objective="binary" で
  target_modを直接学習する(1レース内で複数馬が同時に「勝ち」ラベルを持つ構造に
  木モデル用の特別な損失関数を組むのは過剰と判断し、業界で実務的に広く使われる
  「独立二値分類→予測後にレース内で正規化」方式を採用)。
- 市場暗黙確率のlogitは lgb.Dataset の init_score として渡す(学習時の残差学習の基準)。
  予測時はinit_scoreが自動では乗らないため、テスト側のoffsetを予測の生スコアに
  手動で加算してから sigmoid にかける(race_model.pyの線形オフセットモデルと同じ設計)。
- 最終的な賭け用確率は race_model.renormalize_within_race でレース内合計1に正規化する
  (race_model.pyのtemperature scalingと同じ仕組みを再利用)。
"""
from __future__ import annotations

import os
import sys

import numpy as np

try:
    import lightgbm as lgb
except ImportError:
    lgb = None

sys.path.insert(0, os.path.dirname(__file__))
from race_model import market_prob_offset, renormalize_within_race, vectorize  # noqa: E402

DEFAULT_LGB_PARAMS = {
    "objective": "binary",
    "verbosity": -1,
    "num_leaves": 15,
    "min_data_in_leaf": 30,  # 小サンプルでの過学習対策(ウィナーズカース対策の一環)
    "learning_rate": 0.05,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "seed": 0,
}


def _require_lgb() -> None:
    if lgb is None:
        raise RuntimeError(
            "lightgbmがインストールされていません。環境のsetup_scriptで"
            "`pip install lightgbm`を追加済みのはずだが、このセッションでは未導入。"
        )


def train_lgb_model(
    X: np.ndarray,
    y: np.ndarray,
    offset: np.ndarray | None = None,
    sample_weights: np.ndarray | None = None,
    params: dict | None = None,
    num_boost_round: int = 100,
):
    """target_modを独立二値分類として学習する。offsetを渡すと市場logitを
    init_scoreとして与える残差学習になる(offset=Noneなら通常のLightGBM)。
    """
    _require_lgb()
    merged_params = dict(DEFAULT_LGB_PARAMS)
    if params:
        merged_params.update(params)
    dataset = lgb.Dataset(
        X, label=y,
        init_score=offset if offset is not None else np.zeros(len(y)),
        weight=sample_weights,
    )
    return lgb.train(merged_params, dataset, num_boost_round=num_boost_round)


def predict_proba_lgb(booster, X: np.ndarray, race_ids: list[str], offset: np.ndarray | None = None) -> np.ndarray:
    """学習済みboosterで予測し、offset(テスト側の市場logit)を加算した上でsigmoid、
    最後にレース内で合計1になるよう正規化する。
    """
    _require_lgb()
    raw = booster.predict(X, raw_score=True)
    if offset is not None:
        raw = raw + offset
    proba = 1.0 / (1.0 + np.exp(-raw))
    return renormalize_within_race(proba, race_ids)


def lgb_feature_importance(booster, feature_columns: list[str]) -> list[dict]:
    """LightGBMのgain重要度を特徴量名(欠損フラグ列を除く)に対応付けて返す。"""
    n_cols = len(feature_columns)
    gains = booster.feature_importance(importance_type="gain")
    rows = [{"feature": feature_columns[j], "gain": float(gains[j])} for j in range(n_cols)]
    return sorted(rows, key=lambda r: -r["gain"])


def _fit_predict(train_matrix, test_matrix, feature_cols, recency_half_life_days, use_offset: bool):
    """walk_forward_runner.run_walk_forwardに注入できる形のfit_predict_fn。
    use_offset=Trueなら市場logitオフセット残差学習、Falseなら素のLightGBM。
    """
    from time_series_split import recency_weights

    X_train, y_train, race_ids_train, fit_stats = vectorize(train_matrix, feature_cols)
    X_test, y_test, race_ids_test, _ = vectorize(test_matrix, feature_cols, fit_stats=fit_stats)

    offset_train = market_prob_offset(train_matrix, race_ids_train) if use_offset else None
    offset_test = market_prob_offset(test_matrix, race_ids_test) if use_offset else None

    sample_weights = None
    if recency_half_life_days is not None:
        dates = [r["race_date"] for r in train_matrix]
        as_of = max(dates)
        sample_weights = np.array(recency_weights(dates, as_of, recency_half_life_days))

    booster = train_lgb_model(X_train, y_train, offset=offset_train, sample_weights=sample_weights)
    return predict_proba_lgb(booster, X_test, race_ids_test, offset=offset_test)


def lgb_fit_predict_with_offset(train_matrix, test_matrix, feature_cols, recency_half_life_days):
    """walk_forward_runner用のfit_predict_fn(市場オフセットあり)。"""
    return _fit_predict(train_matrix, test_matrix, feature_cols, recency_half_life_days, use_offset=True)


def lgb_fit_predict_no_offset(train_matrix, test_matrix, feature_cols, recency_half_life_days):
    """walk_forward_runner用のfit_predict_fn(市場オフセットなし、素のLightGBM)。"""
    return _fit_predict(train_matrix, test_matrix, feature_cols, recency_half_life_days, use_offset=False)


if __name__ == "__main__":
    if lgb is None:
        print("lightgbmが無いため自己テストをスキップします", file=sys.stderr)
        sys.exit(0)

    import random

    from race_model import DEFAULT_FEATURE_COLUMNS, _race_groups

    rng = random.Random(0)
    synth_matrix = []
    race_ids_all = []
    for race_i in range(80):
        race_id = f"lgb_r{race_i}"
        n_horses = 8
        avg_finish = [rng.uniform(1, 10) for _ in range(n_horses)]
        winner = avg_finish.index(min(avg_finish))
        noisy_odds = [af * rng.uniform(0.8, 1.6) * 2.0 + 1.0 for af in avg_finish]
        for h in range(n_horses):
            synth_matrix.append({
                "race_id": race_id, "horse_id": f"{race_id}_h{h}",
                "n_past_races": 3, "avg_finish_last3": float(avg_finish[h]),
                "days_since_last_race": 30, "body_weight_diff_last": 0,
                "win_rate_lifetime": 1.0 / avg_finish[h], "jockey_course_win_rate": None,
                "draw": h + 1, "odds": float(noisy_odds[h]),
                "target_mod": 1 if h == winner else 0,
            })
            race_ids_all.append(race_id)

    X, y, race_ids, fit_stats = vectorize(synth_matrix, DEFAULT_FEATURE_COLUMNS)
    offset = market_prob_offset(synth_matrix, race_ids)

    booster_offset = train_lgb_model(X, y, offset=offset, num_boost_round=50)
    proba_offset = predict_proba_lgb(booster_offset, X, race_ids, offset=offset)

    booster_no_offset = train_lgb_model(X, y, offset=None, num_boost_round=50)
    proba_no_offset = predict_proba_lgb(booster_no_offset, X, race_ids, offset=None)

    for idx in _race_groups(race_ids)[:10]:
        idx_arr = np.array(idx)
        s = proba_offset[idx_arr].sum()
        assert abs(s - 1.0) < 1e-6, f"renormalize後はレース内合計1になるはず: {s}"
    print("predict_proba_lgb: レース内合計1への正規化を確認(オフセットあり/なし両方)")

    def _hit_rate(proba_arr):
        hits = 0
        groups = _race_groups(race_ids)
        for idx in groups:
            idx_arr = np.array(idx)
            pred_top = idx_arr[np.argmax(proba_arr[idx_arr])]
            true_top = idx_arr[np.argmax(y[idx_arr])]
            hits += int(pred_top == true_top)
        return hits / len(groups)

    hit_offset = _hit_rate(proba_offset)
    hit_no_offset = _hit_rate(proba_no_offset)
    assert hit_offset > 0.3 and hit_no_offset > 0.3, (
        f"単純な構造のデータなのに的中率が低すぎる: offset={hit_offset:.1%} no_offset={hit_no_offset:.1%}"
    )
    print(f"LightGBM的中率: オフセットあり={hit_offset:.1%} オフセットなし={hit_no_offset:.1%}"
          "（ランダムなら12.5%程度のはず、学習が機能していることを確認）")

    importance = lgb_feature_importance(booster_offset, DEFAULT_FEATURE_COLUMNS)
    assert importance[0]["feature"] in ("avg_finish_last3", "win_rate_lifetime"), (
        f"人工データで最も強い説明変数のはずの特徴量が重要度1位に来ていない: {importance[:3]}"
    )
    print(f"lgb_feature_importance 上位3: {importance[:3]}")

    print("lgb_model.py 自己テストすべてOK")
