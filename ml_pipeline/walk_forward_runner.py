#!/usr/bin/env python3
"""walk-forward-runner: 複数ウィンドウでのウォークフォワード検証 + 直近重視の重み付け。

設計方針(持ち主依頼「ウォークフォワード検証ランナー(直近重み付け含む)」):
- time_series_split.walk_forward_windowsで複数の(Train, Test)ウィンドウを作り、
  各ウィンドウで独立に学習・評価し、Testの予測(out-of-sample)を全ウィンドウ分
  プールしてから最終評価する(標準的なウォークフォワード検証の手法)。
- モデルの学習・予測ロジックは本ファイルに持たず、呼び出し側が
  fit_predict_fn(train_matrix, test_matrix, feature_cols, recency_half_life_days)
  -> test_matrixと同じ順序の予測確率配列、として注入する(race_model.pyの線形
  オフセットモデルでもLightGBMモデルでも同じランナーで評価できるようにする)。
- 直近重視の重み付けはtime_series_split.recency_weights(半減期ベース)を各ウィンドウの
  Train内で使う(ユーザー依頼セクション2「レジームシフトへの対応」)。
"""
from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from build_features import build_feature_matrix  # noqa: E402
from time_series_split import recency_weights, walk_forward_windows  # noqa: E402
from race_model import (  # noqa: E402
    market_prob_offset,
    predict_proba_with_offset,
    train_race_model_with_offset,
    vectorize,
)

FitPredictFn = "Callable[[list[dict], list[dict], list[str], float | None], np.ndarray]"


def run_walk_forward(
    records: list[dict],
    feature_cols: list[str],
    fit_predict_fn,
    min_train_months: int = 24,
    test_months: int = 3,
    step_months: int = 3,
    min_jockey_rides: int = 5,
    recency_half_life_days: float | None = None,
    full_history: list[dict] | None = None,
) -> tuple[list[dict], list[dict]]:
    """複数ウィンドウを回し、各ウィンドウのTest予測を1つのリストにプールして返す。
    戻り値: (pooled_test_rows(各行にmodel_probを追加), window_summaries)

    full_history: 省略時はウィンドウのTrain+Test(records由来)のみを特徴量の履歴に使う。
    recordsを等級等で絞り込んである場合(例: G3以上限定の再評価)、指定すると
    絞り込み前の全データを履歴として使える(build_feature_matrixは対象行より厳密に
    前の日付のみ使うため、未来方向のリークは生じない。PDCA#4のG3限定版で、
    対象外クラスの過去走も「馬の実力の履歴」として正しく使うために追加、2026-11-29)。
    """
    windows = walk_forward_windows(records, min_train_months, test_months, step_months)
    assert windows, (
        "ウォークフォワード窓が1つも生成されなかった"
        "(min_train_monthsがデータ期間より長すぎないか確認すること)"
    )

    pooled: list[dict] = []
    summaries: list[dict] = []
    for w in windows:
        if not w["train"] or not w["test"]:
            continue
        history_pool = full_history if full_history is not None else (w["train"] + w["test"])
        train_matrix = build_feature_matrix(w["train"], history_pool=history_pool, min_jockey_rides=min_jockey_rides)
        test_matrix = build_feature_matrix(w["test"], history_pool=history_pool, min_jockey_rides=min_jockey_rides)

        proba_test = fit_predict_fn(train_matrix, test_matrix, feature_cols, recency_half_life_days)
        assert len(proba_test) == len(test_matrix), (
            f"fit_predict_fnの返り値の長さがtest_matrixと一致しない: {len(proba_test)} vs {len(test_matrix)}"
        )
        for row, p in zip(test_matrix, proba_test):
            pooled.append({**row, "model_prob": float(p)})

        summaries.append({
            "train_end": w["train_end"], "test_end": w["test_end"],
            "n_train": len(train_matrix), "n_test": len(test_matrix),
        })

    return pooled, summaries


def linear_offset_fit_predict(
    train_matrix: list[dict], test_matrix: list[dict],
    feature_cols: list[str], recency_half_life_days: float | None,
) -> np.ndarray:
    """race_model.pyの市場オフセット残差線形モデルを使うfit_predict_fnの参照実装。
    PDCA#4でLightGBM版と比較するベースラインとして使う。
    """
    X_train, y_train, race_ids_train, fit_stats = vectorize(train_matrix, feature_cols)
    X_test, y_test, race_ids_test, _ = vectorize(test_matrix, feature_cols, fit_stats=fit_stats)

    offset_train = market_prob_offset(train_matrix, race_ids_train)
    offset_test = market_prob_offset(test_matrix, race_ids_test)

    sample_weights = None
    if recency_half_life_days is not None:
        dates = [r["race_date"] for r in train_matrix]
        as_of = max(dates)  # Train内の最新日付を基準に直近重視の重みを付ける
        sample_weights = np.array(recency_weights(dates, as_of, recency_half_life_days))

    w = train_race_model_with_offset(
        X_train, y_train, race_ids_train, offset_train, sample_weights=sample_weights
    )
    return predict_proba_with_offset(X_test, race_ids_test, w, offset_test)


if __name__ == "__main__":
    import random

    from race_model import DEFAULT_FEATURE_COLUMNS

    # 自己テスト用の合成データ: 2年強(min_train_months=12なので複数窓が出るよう調整)に
    # わたる月次レースを生成する。avg_finish_last3が最小の馬が勝つ単純な構造。
    rng = random.Random(0)
    records = []
    for month_i in range(20):  # 20ヶ月分、各月4レース
        year = 2024 + (month_i // 12)
        month = (month_i % 12) + 1
        for race_i in range(4):
            race_id = f"wf_r{month_i}_{race_i}"
            race_date = f"{year}-{month:02d}-{(race_i * 7) % 28 + 1:02d}"
            n_horses = 6
            avg_finish = [rng.uniform(1, 10) for _ in range(n_horses)]
            winner = avg_finish.index(min(avg_finish))
            odds = [af * rng.uniform(0.8, 1.6) * 2.0 + 1.0 for af in avg_finish]
            for h in range(n_horses):
                records.append({
                    "race_id": race_id, "race_date": race_date, "horse_id": f"{race_id}_h{h}",
                    "jockey_id": f"j{h}", "trainer_id": f"t{h}", "draw": h + 1,
                    "course_id": "ctest", "surface": "turf", "odds": float(odds[h]),
                    "popularity": 1, "finish_position": 1 if h == winner else h + 2,
                    "time_diff_sec": 0.0 if h == winner else 0.5,
                    "n_past_races": 3, "avg_finish_last3": float(avg_finish[h]),
                    "win_rate_lifetime": 1.0 / avg_finish[h],
                    "target": 1 if h == winner else 0,
                    "target_mod": 1 if h == winner else 0,
                })

    pooled, summaries = run_walk_forward(
        records, DEFAULT_FEATURE_COLUMNS, linear_offset_fit_predict,
        min_train_months=12, test_months=3, step_months=3,
    )
    assert len(summaries) >= 2, f"20ヶ月分のデータなら複数窓が出るはず: {len(summaries)}個"
    print(f"run_walk_forward: {len(summaries)}個の窓、プールされたTest予測{len(pooled)}行")
    for s in summaries:
        print(f"  train_end={s['train_end']} test_end={s['test_end']} "
              f"n_train={s['n_train']} n_test={s['n_test']}")

    # 窓が時系列順に進み、各窓のtest_endが単調増加しているか(ウォークフォワードの基本制約)
    test_ends = [s["test_end"] for s in summaries]
    assert test_ends == sorted(test_ends), "ウィンドウのtest_endは時系列順に増加するはず"
    print("run_walk_forward: ウィンドウが時系列順に進むことを確認")

    # プールされた予測がレース内で合計1近辺になっているか(各ウィンドウ内でpredict_proba_with_offsetの
    # 制約が守られていることの間接確認)
    by_race: dict[str, list[float]] = {}
    for row in pooled:
        by_race.setdefault(row["race_id"], []).append(row["model_prob"])
    for rid, probs in list(by_race.items())[:5]:
        assert abs(sum(probs) - 1.0) < 1e-6, f"レース{rid}内の予測確率合計が1になっていない: {sum(probs)}"
    print("run_walk_forward: プールされた予測もレース内で合計1になっていることを確認")

    # 直近重視の重み付け(recency_half_life_days)を指定した場合でも動作するか確認
    pooled_weighted, summaries_weighted = run_walk_forward(
        records, DEFAULT_FEATURE_COLUMNS, linear_offset_fit_predict,
        min_train_months=12, test_months=3, step_months=3, recency_half_life_days=180.0,
    )
    assert len(pooled_weighted) == len(pooled), "重み付けの有無でプール件数は変わらないはず"
    print("run_walk_forward: recency_half_life_days指定でも正常に動作することを確認")

    print("walk_forward_runner.py 自己テストすべてOK")
