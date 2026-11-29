#!/usr/bin/env python3
"""race-model: レース内softmaxロジスティック回帰(numpyのみ、新規重依存ライブラリ不要)。

設計方針(ユーザー依頼セクション3・4):
- 1レース=1個の多項分類問題として扱う(出走馬の中で「誰が勝つか」のsoftmax)。
  単純な二値分類(勝った/負けた)にすると、出走頭数が違うレース間で損失のスケールが
  揃わない問題があるため、レース単位でsoftmaxをかける。
- 特徴量重要度は標準化した回帰係数の絶対値で近似する(線形モデルなので透明で説明可能。
  LightGBM等の木モデルは本バージョンでは使わない方針。理由はml_pipeline/README.md参照
  — 新規重依存ライブラリをこのセッションで追加するには環境のsetup script変更が必要で、
  持ち主の追加承認事項になるため、まずはnumpyのみで動く透明なモデルから始める)。
- 直近重視の重み付け(time_series_split.recency_weights)に対応する
  (ユーザー依頼セクション2「レジームシフトへの対応」)。

重要な注意: build_features.pyのmissing_reasonsはNoneのまま保持するのが正しいが、
数値モデルの入力にする際はNoneを扱えないため、本ファイルの vectorize() でのみ
平均値で埋め、同時に「欠損だったか」を示す二値列を追加する(モデル入力層限定の処理。
record層でNoneを平均で埋めることとは意味が違う——モデルに「欠損だった」という
情報も一緒に渡すことで、黒塗りにしない)。
"""
from __future__ import annotations

import numpy as np

DEFAULT_FEATURE_COLUMNS = [
    "n_past_races",
    "avg_finish_last3",
    "last_finish_position",
    "last_time_diff_sec",
    "days_since_last_race",
    "body_weight_diff_last",
    "win_rate_lifetime",
    "turf_recent_avg_finish",
    "dirt_recent_avg_finish",
    "jockey_course_win_rate",
    "trainer_course_win_rate",
    "draw",
]


def vectorize(
    matrix: list[dict],
    feature_columns: list[str] = DEFAULT_FEATURE_COLUMNS,
    fit_stats: dict[str, float] | None = None,
) -> tuple[np.ndarray, np.ndarray, list[str], dict[str, float]]:
    """特徴量行列(dictのリスト)をnumpy配列化する。
    fit_statsを渡さない場合(=Train)は、このデータから列平均を計算して返す。
    fit_statsを渡す場合(=Valid/Test)は、Trainで計算した平均を使う
    (Valid/Test自身の平均で埋めるとそれ自体がリークになるため、必ずTrainの統計を使い回す)。
    返り値: X(欠損フラグ列を含む), y(target_mod), race_ids, fit_stats(今回使った平均)
    """
    raw_cols = {c: [row.get(c) for row in matrix] for c in feature_columns}

    if fit_stats is None:
        fit_stats = {}
        for c in feature_columns:
            observed = [v for v in raw_cols[c] if v is not None]
            fit_stats[c] = (sum(observed) / len(observed)) if observed else 0.0

    n = len(matrix)
    n_cols = len(feature_columns)
    X = np.zeros((n, n_cols * 2), dtype=float)  # 各特徴量 + その欠損フラグ
    for j, c in enumerate(feature_columns):
        mean = fit_stats[c]
        for i, v in enumerate(raw_cols[c]):
            if v is None:
                X[i, j] = mean
                X[i, j + n_cols] = 1.0  # 欠損フラグ
            else:
                X[i, j] = float(v)

    y = np.array([row["target_mod"] for row in matrix], dtype=float)
    race_ids = [row["race_id"] for row in matrix]
    return X, y, race_ids, fit_stats


def _race_groups(race_ids: list[str]) -> list[list[int]]:
    groups: dict[str, list[int]] = {}
    for i, rid in enumerate(race_ids):
        groups.setdefault(rid, []).append(i)
    return list(groups.values())


def _softmax(scores: np.ndarray) -> np.ndarray:
    shifted = scores - scores.max()
    exp = np.exp(shifted)
    return exp / exp.sum()


def train_race_model(
    X: np.ndarray,
    y: np.ndarray,
    race_ids: list[str],
    l2: float = 1.0,
    lr: float = 0.1,
    n_iter: int = 500,
    sample_weights: np.ndarray | None = None,
) -> np.ndarray:
    """レース内softmax多項ロジスティック回帰をフルバッチ勾配降下で学習する。
    sample_weightsは行ごとの重み(recency_weights等)。レース内の各馬の勾配に掛ける。
    """
    groups = _race_groups(race_ids)
    n, d = X.shape
    w = np.zeros(d)
    if sample_weights is None:
        sample_weights = np.ones(n)

    for _ in range(n_iter):
        grad = l2 * w  # L2正則化項
        scores = X @ w
        for idx in groups:
            idx = np.array(idx)
            p = _softmax(scores[idx])
            diff = (p - y[idx]) * sample_weights[idx]
            grad += X[idx].T @ diff
        w -= lr * grad / max(n, 1)
    return w


def predict_proba(X: np.ndarray, race_ids: list[str], w: np.ndarray) -> np.ndarray:
    """レース内で合計1になる勝率予測を返す。"""
    scores = X @ w
    proba = np.zeros_like(scores)
    for idx in _race_groups(race_ids):
        idx = np.array(idx)
        proba[idx] = _softmax(scores[idx])
    return proba


def feature_importance(w: np.ndarray, feature_columns: list[str] = DEFAULT_FEATURE_COLUMNS) -> list[dict]:
    """標準化係数の絶対値で特徴量重要度を近似する(欠損フラグ列は除く)。
    ユーザー依頼セクション3「特徴量重要度を出力して寄与度を分析する」に対応。
    """
    n_cols = len(feature_columns)
    rows = [
        {"feature": feature_columns[j], "weight": float(w[j]), "abs_weight": abs(float(w[j]))}
        for j in range(n_cols)
    ]
    return sorted(rows, key=lambda r: -r["abs_weight"])


if __name__ == "__main__":
    # 自己テスト用の合成レース: avg_finish_last3が小さい(過去の着順が良い)馬ほど
    # 今回勝ちやすい、という単純な構造を人工的に作り、モデルがその方向を学習できるか確認する。
    rng = np.random.RandomState(0)
    synth_matrix = []
    for race_i in range(60):
        race_id = f"synth_r{race_i}"
        n_horses = 8
        avg_finish = rng.uniform(1, 10, size=n_horses)
        # avg_finishが最小(過去成績最良)の馬を1着にする単純な生成規則
        winner = int(np.argmin(avg_finish))
        for h in range(n_horses):
            synth_matrix.append({
                "race_id": race_id,
                "horse_id": f"{race_id}_h{h}",
                "n_past_races": 3,
                "avg_finish_last3": float(avg_finish[h]),
                "days_since_last_race": 30,
                "body_weight_diff_last": 0,
                "win_rate_lifetime": 1.0 / avg_finish[h],
                "jockey_course_win_rate": None,  # 意図的に欠損を混ぜる
                "draw": h + 1,
                "target_mod": 1 if h == winner else 0,
            })

    X, y, race_ids, fit_stats = vectorize(synth_matrix)
    assert X.shape[0] == len(synth_matrix)
    assert X.shape[1] == len(DEFAULT_FEATURE_COLUMNS) * 2, "特徴量列+欠損フラグ列の数が合わない"
    # jockey_course_win_rateは全行欠損なので、欠損フラグ列が全て1になっているはず
    jockey_col_idx = DEFAULT_FEATURE_COLUMNS.index("jockey_course_win_rate")
    missing_flag_idx = jockey_col_idx + len(DEFAULT_FEATURE_COLUMNS)
    assert np.all(X[:, missing_flag_idx] == 1.0), "全欠損のはずの列で欠損フラグが立っていない"
    print(f"vectorize: X.shape={X.shape}, 欠損フラグ列が正しく立っていることを確認")

    w = train_race_model(X, y, race_ids, l2=0.5, lr=0.3, n_iter=300)
    proba = predict_proba(X, race_ids, w)

    # 各レースで予測確率トップの馬が、実際にavg_finish_last3最小(=真の1着)と
    # 一致する割合(train内の的中率)が、ランダム(1/8=12.5%)より十分高いことを確認
    hits = 0
    for idx in _race_groups(race_ids):
        idx_arr = np.array(idx)
        pred_top = idx_arr[np.argmax(proba[idx_arr])]
        true_top = idx_arr[np.argmax(y[idx_arr])]
        hits += int(pred_top == true_top)
    hit_rate = hits / len(_race_groups(race_ids))
    assert hit_rate > 0.3, f"単純な構造のデータなのに的中率が低すぎる(学習が機能していない): {hit_rate:.1%}"
    print(f"学習後のtrain的中率: {hit_rate:.1%}（ランダムなら12.5%程度のはず、学習が機能していることを確認）")

    # feature_importance: avg_finish_last3(符号は負のはず、値が小さいほど勝ちやすい)が
    # 上位に来ることを確認(人工的に最も強い説明変数にしたため)
    importance = feature_importance(w)
    top_feature = importance[0]["feature"]
    assert top_feature in ("avg_finish_last3", "win_rate_lifetime"), (
        f"人工データで最も強い説明変数のはずの特徴量が重要度1位に来ていない: {importance}"
    )
    avg_finish_weight = next(r["weight"] for r in importance if r["feature"] == "avg_finish_last3")
    assert avg_finish_weight < 0, (
        f"avg_finish_last3は値が小さい(成績が良い)ほど勝ちやすい設計のため、"
        f"学習された重みは負のはず: {avg_finish_weight}"
    )
    print(f"feature_importance 上位3: {importance[:3]}")

    # 予測確率がレースごとに正しく合計1になっているか(softmaxの基本制約)
    for idx in _race_groups(race_ids):
        s = proba[np.array(idx)].sum()
        assert abs(s - 1.0) < 1e-6, f"レース内の予測確率の合計が1になっていない: {s}"
    print("predict_proba: 各レース内で予測確率の合計が1になっていることを確認")

    print("race_model.py 自己テストすべてOK")
