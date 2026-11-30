#!/usr/bin/env python3
"""race-model: レース内softmaxロジスティック回帰(numpyのみ、新規重依存ライブラリ不要)。

設計方針(ユーザー依頼セクション3・4):
- 1レース=1個の多項分類問題として扱う(出走馬の中で「誰が勝つか」のsoftmax)。
  単純な二値分類(勝った/負けた)にすると、出走頭数が違うレース間で損失のスケールが
  揃わない問題があるため、レース単位でsoftmaxをかける。
- 特徴量は学習時にTrain統計(平均・標準偏差)で標準化してから学習する(2026-11-29、
  本格PDCA#1で発覚した問題の修正: 標準化しないと、生の値のスケールが大きい特徴量
  (例: 着順ベースの特徴量は1〜18、win_rate_lifetimeは0〜1)ほど係数が不当に小さく出て、
  「|係数|が大きい=重要」という特徴量重要度の前提が崩れていた。標準化により係数が
  真に比較可能になる)。
- 特徴量重要度は標準化した回帰係数の絶対値で近似する(線形モデルなので透明で説明可能。
  LightGBM等の木モデルは本バージョンでは使わない方針。理由はml_pipeline/README.md参照
  — 新規重依存ライブラリをこのセッションで追加するには環境のsetup script変更が必要で、
  持ち主の追加承認事項になるため、まずはnumpyのみで動く透明なモデルから始める)。
- 直近重視の重み付け(time_series_split.recency_weights)に対応する
  (ユーザー依頼セクション2「レジームシフトへの対応」)。
- PDCA#3(2026-11-29、持ち主依頼「市場暗黙確率を事前確率/オフセットとした残差学習」):
  本格PDCA#1〜#2で判明した通り、現行の特徴量だけではオッズが織り込む市場の情報量に
  太刀打ちできない。market_prob_offset()で市場内包確率のlogitを「学習しない定数項
  (オフセット)」として与え、train_race_model_with_offset()はそこからの**残差**だけを
  Xから学習する。モデルは「市場を再現すること」にパラメータを使わずに済み、
  「市場からの乖離」の学習に集中できる(分散低減、過学習しにくい設計)。

重要な注意: build_features.pyのmissing_reasonsはNoneのまま保持するのが正しいが、
数値モデルの入力にする際はNoneを扱えないため、本ファイルの vectorize() でのみ
平均値で埋め、同時に「欠損だったか」を示す二値列を追加する(モデル入力層限定の処理。
record層でNoneを平均で埋めることとは意味が違う——モデルに「欠損だった」という
情報も一緒に渡すことで、黒塗りにしない)。
"""
from __future__ import annotations

import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from probability_model import market_implied_probabilities  # noqa: E402

# 学習ラベル(PDCA#12、2026-11-30): 真の1着(finish_position==1)。旧"target_mod"は「タイム差0.0秒」も
# 勝ちとみなしハナ・アタマ差の2着も1扱いにする(Testの約19%のレースで複数馬が1)ため、既定を"target"へ変更。
# 旧結果の再現にだけ"target_mod"へ切り替える(run_pdca4.pyの--label mod)。vectorizeは呼び出し時に参照する。
LABEL_KEY = "target"

DEFAULT_FEATURE_COLUMNS = [
    "n_past_races",
    "avg_finish_last3",
    "last_finish_position",
    "last_time_diff_sec",
    "days_since_last_race",
    "body_weight_diff_last",
    "win_rate_lifetime",
    "same_surface_recent_avg_finish",
    "jockey_course_win_rate",
    "trainer_course_win_rate",
    "draw",
    # PDCA#3(2026-11-29)で追加: クラス昇降級・距離/馬場変更・乗替り・脚質・補正タイム指標
    "class_rank_change",
    "distance_change",
    "surface_change",
    "jockey_switch",
    "weight_kg_change",
    "is_layoff_return",
    "last_running_style",
    "course_adjusted_speed_index",
    "class_change_x_win_rate",
    "distance_change_x_surface_form",
    "layoff_x_avg_finish",
    # PDCA#7(2026-11-30)で追加: 同レース内の展開負荷(逃げ・先行馬比率)
    "race_pace_load_ratio",
    # PDCA#9(2026-11-30)で追加: 自馬の逃げ先行度×同レース他馬の逃げ先行頭数
    # (race_pace_load_ratioと異なり馬ごとに値が異なるため、線形softmaxモデルでも
    # 数学的に予測へ影響できる。build_features.pyのコメント・PDCA_LOG.md参照)
    "pace_pressure_interaction",
]


def vectorize(
    matrix: list[dict],
    feature_columns: list[str] = DEFAULT_FEATURE_COLUMNS,
    fit_stats: dict[str, dict[str, float]] | None = None,
    label_key: str | None = None,
) -> tuple[np.ndarray, np.ndarray, list[str], dict[str, dict[str, float]]]:
    """特徴量行列(dictのリスト)をnumpy配列化し、標準化(平均0・分散1)する。
    fit_statsを渡さない場合(=Train)は、このデータから列ごとの平均・標準偏差を計算して返す。
    fit_statsを渡す場合(=Valid/Test)は、Trainで計算した平均・標準偏差を使う
    (Valid/Test自身の統計で標準化するとそれ自体がリークになるため、必ずTrainの統計を使い回す)。
    欠損値は標準化後の平均(=0)で埋め、別途欠損フラグ列を立てる(モデル入力層限定の処理、
    本ファイル冒頭のdocstring参照)。
    返り値: X(欠損フラグ列を含む), y(label_key列、省略時はモジュール定数LABEL_KEY=真の1着"target"), race_ids, fit_stats(今回使った平均・標準偏差)
    """
    raw_cols = {c: [row.get(c) for row in matrix] for c in feature_columns}

    if fit_stats is None:
        fit_stats = {}
        for c in feature_columns:
            observed = [float(v) for v in raw_cols[c] if v is not None]
            mean = (sum(observed) / len(observed)) if observed else 0.0
            if len(observed) >= 2:
                var = sum((v - mean) ** 2 for v in observed) / (len(observed) - 1)
                std = var**0.5
            else:
                std = 0.0
            fit_stats[c] = {"mean": mean, "std": std if std > 1e-9 else 1.0}  # 定数列はstd=1で除算回避

    n = len(matrix)
    n_cols = len(feature_columns)
    X = np.zeros((n, n_cols * 2), dtype=float)  # 各特徴量(標準化済み) + その欠損フラグ
    for j, c in enumerate(feature_columns):
        mean = fit_stats[c]["mean"]
        std = fit_stats[c]["std"]
        for i, v in enumerate(raw_cols[c]):
            if v is None:
                X[i, j] = 0.0  # 標準化後の平均値(欠損フラグと組み合わせて「欠損だった」を伝える)
                X[i, j + n_cols] = 1.0  # 欠損フラグ
            else:
                X[i, j] = (float(v) - mean) / std

    y = np.array([row[label_key or LABEL_KEY] for row in matrix], dtype=float)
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
    l2: float = 5.0,
    lr: float = 0.1,
    n_iter: int = 500,
    sample_weights: np.ndarray | None = None,
) -> np.ndarray:
    """レース内softmax多項ロジスティック回帰をフルバッチ勾配降下で学習する。
    sample_weightsは行ごとの重み(recency_weights等)。レース内の各馬の勾配に掛ける。

    l2のデフォルトを1.0→5.0に強化(2026-11-29、本格PDCA#1で発覚した問題の修正):
    特徴量が標準化された後は、l2=1.0程度では共線性の強い特徴量(例: 旧turf/dirt分割時の
    同系列2特徴量)の係数が不安定になり符号が反転することがあった。L2正則化を強めることで、
    相関の強い特徴量間で係数を分散させ、安定した(符号が頻繁に反転しない)解に近づける。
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


def market_prob_offset(matrix: list[dict], race_ids: list[str]) -> np.ndarray:
    """matrix(各行が"odds"を持つ)から、レース単位の市場内包確率を計算し、そのlogitを
    「学習しないオフセット」として返す(train_race_model_with_offsetに渡す用)。
    オッズが無い行はオフセット0になる(=市場情報が無い扱い。運用上はオッズ欠損行は
    EV計算にも使えないため、通常はそもそも訓練・評価対象から除外すること)。
    """
    eps = 1e-6
    offset = np.zeros(len(matrix))
    by_race: dict[str, list[int]] = {}
    for i, rid in enumerate(race_ids):
        by_race.setdefault(rid, []).append(i)
    for idxs in by_race.values():
        odds_map = {str(i): matrix[i]["odds"] for i in idxs if matrix[i].get("odds")}
        if not odds_map:
            continue
        probs = market_implied_probabilities(odds_map)
        for i in idxs:
            p = probs.get(str(i))
            if p is not None:
                p = min(max(p, eps), 1.0 - eps)
                offset[i] = math.log(p / (1.0 - p))
    return offset


def train_race_model_with_offset(
    X: np.ndarray,
    y: np.ndarray,
    race_ids: list[str],
    offset: np.ndarray,
    l2: float = 5.0,
    lr: float = 0.1,
    n_iter: int = 500,
    sample_weights: np.ndarray | None = None,
) -> np.ndarray:
    """市場暗黙確率のlogit(offset)を固定の定数項として与え、そこからの**残差**だけを
    Xから学習する(train_race_modelと同じ勾号降下だが、score = offset + X@w とする点が違い、
    offset自体は勾配に含めず更新しない)。offsetが全て0ならtrain_race_modelと数学的に同一になる。
    """
    groups = _race_groups(race_ids)
    n, d = X.shape
    w = np.zeros(d)
    if sample_weights is None:
        sample_weights = np.ones(n)

    for _ in range(n_iter):
        grad = l2 * w
        scores = offset + X @ w
        for idx in groups:
            idx = np.array(idx)
            p = _softmax(scores[idx])
            diff = (p - y[idx]) * sample_weights[idx]
            grad += X[idx].T @ diff
        w -= lr * grad / max(n, 1)
    return w


def predict_proba_with_offset(X: np.ndarray, race_ids: list[str], w: np.ndarray, offset: np.ndarray) -> np.ndarray:
    """train_race_model_with_offsetで学習したwを使い、オフセット込みで予測確率を返す。"""
    scores = offset + X @ w
    proba = np.zeros_like(scores)
    for idx in _race_groups(race_ids):
        idx = np.array(idx)
        proba[idx] = _softmax(scores[idx])
    return proba


def fit_temperature_scaling(
    proba: np.ndarray, y: np.ndarray, lr: float = 0.1, n_iter: int = 500
) -> tuple[float, float]:
    """確率較正(temperature scaling/Platt scaling、2026-11-29追加): 生のsoftmax出力を
    2パラメータ(a=温度の逆数相当, b=バイアス)のロジスティック変換で較正する。
    本格PDCA#1で、予測確率80-100%帯の実勝率が10.0%しかない(過信)という
    キャリブレーション崩壊が発覚したため、Valid側でa,bを学習し、Test側に適用する想定。
    calibrated_p = sigmoid(a * logit(p) + b)。a<1は過信(オーバーコンフィデンス)の緩和に対応する。
    """
    eps = 1e-6
    p = np.clip(proba, eps, 1.0 - eps)
    logit = np.log(p / (1.0 - p))
    a, b = 1.0, 0.0
    for _ in range(n_iter):
        z = a * logit + b
        pred = 1.0 / (1.0 + np.exp(-z))
        grad_a = float(np.mean((pred - y) * logit))
        grad_b = float(np.mean(pred - y))
        a -= lr * grad_a
        b -= lr * grad_b
    return a, b


def apply_temperature_scaling(proba: np.ndarray, a: float, b: float) -> np.ndarray:
    """fit_temperature_scalingで学習したa,bを使って確率を較正する。"""
    eps = 1e-6
    p = np.clip(proba, eps, 1.0 - eps)
    logit = np.log(p / (1.0 - p))
    z = a * logit + b
    return 1.0 / (1.0 + np.exp(-z))


def renormalize_within_race(proba: np.ndarray, race_ids: list[str]) -> np.ndarray:
    """較正後の確率はレース内で合計1でなくなるため、レースごとに再正規化する
    (「レース内で誰かが必ず1着になる」というsoftmaxの制約を較正後も保つ)。
    """
    out = np.array(proba, dtype=float)
    for idx in _race_groups(race_ids):
        idx = np.array(idx)
        s = out[idx].sum()
        if s > 0:
            out[idx] = out[idx] / s
        else:
            out[idx] = 1.0 / len(idx)  # 退化ケース(全馬0)は一様分布にフォールバック
    return out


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
        # 市場オッズ: avg_finishにある程度相関するが、ノイズを乗せて「市場も完全ではない」
        # ことを表現する(残差学習が市場の見逃しを拾えるかを検証するため)
        noisy_odds = avg_finish * rng.uniform(0.8, 1.6, size=n_horses) * 2.0 + 1.0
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
                "odds": float(noisy_odds[h]),
                "target": 1 if h == winner else 0,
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

    # 市場暗黙確率オフセットの残差学習(PDCA#3、2026-11-29)の自己テスト
    offset = market_prob_offset(synth_matrix, race_ids)
    assert offset.shape == (len(synth_matrix),)
    assert np.all(np.isfinite(offset)), "オフセットが無限大/NaNになっている"
    print(f"market_prob_offset: {len(offset)}件のオフセットを計算(例: {offset[:3]})")

    # offset=0ならtrain_race_model_with_offsetはtrain_race_modelと数学的に同一になるはず
    w_plain = train_race_model(X, y, race_ids, l2=0.5, lr=0.3, n_iter=300)
    w_zero_offset = train_race_model_with_offset(
        X, y, race_ids, np.zeros(len(synth_matrix)), l2=0.5, lr=0.3, n_iter=300
    )
    assert np.allclose(w_plain, w_zero_offset), (
        "オフセット0ならtrain_race_model_with_offsetはtrain_race_modelと一致するはず"
    )
    print("train_race_model_with_offset(offset=0): train_race_modelと数学的に一致することを確認")

    # 市場オフセットのみ(w=0、残差学習なし)での的中率 vs 残差学習込みの的中率を比較
    def _hit_rate(proba_arr):
        hits = 0
        for idx in _race_groups(race_ids):
            idx_arr = np.array(idx)
            pred_top = idx_arr[np.argmax(proba_arr[idx_arr])]
            true_top = idx_arr[np.argmax(y[idx_arr])]
            hits += int(pred_top == true_top)
        return hits / len(_race_groups(race_ids))

    proba_offset_only = np.zeros(len(synth_matrix))
    for idx in _race_groups(race_ids):
        idx_arr = np.array(idx)
        proba_offset_only[idx_arr] = _softmax(offset[idx_arr])
    hit_rate_offset_only = _hit_rate(proba_offset_only)

    w_residual = train_race_model_with_offset(X, y, race_ids, offset, l2=0.5, lr=0.3, n_iter=300)
    proba_residual = predict_proba_with_offset(X, race_ids, w_residual, offset)
    hit_rate_residual = _hit_rate(proba_residual)

    for idx in _race_groups(race_ids):
        s = proba_residual[np.array(idx)].sum()
        assert abs(s - 1.0) < 1e-6, f"オフセット込みでもレース内合計は1になるはず: {s}"

    assert hit_rate_residual >= hit_rate_offset_only, (
        f"残差学習はノイズ入り市場オッズだけの的中率({hit_rate_offset_only:.1%})以上になるはず"
        f"(市場の見逃しをXから拾えているはず): 残差学習後={hit_rate_residual:.1%}"
    )
    print(f"残差学習: 市場オフセットのみの的中率={hit_rate_offset_only:.1%} → "
          f"残差学習込み={hit_rate_residual:.1%}（市場が拾えていない信号をXから補えることを確認）")

    # 確率較正(temperature scaling)の自己テスト: 意図的に過信な(実際より極端な)確率を作り、
    # 較正後に実勝率へ近づくことを確認する
    rng2 = np.random.RandomState(1)
    n_cal = 2000
    true_p = rng2.uniform(0.05, 0.95, size=n_cal)
    y_cal = (rng2.uniform(size=n_cal) < true_p).astype(float)
    # 過信な予測: true_pを0.5から引き離す方向に誇張する(0-1帯も80-100%帯も実際より極端になる)
    overconfident = np.clip(0.5 + (true_p - 0.5) * 2.5, 0.01, 0.99)

    def _calib_error(p, y, n_bins=5):
        errs, weights = [], []
        for lo in range(n_bins):
            mask = (p >= lo / n_bins) & (p < (lo + 1) / n_bins if lo < n_bins - 1 else p <= 1.0)
            if mask.sum() == 0:
                continue
            errs.append(abs(p[mask].mean() - y[mask].mean()))
            weights.append(mask.sum())
        return float(np.average(errs, weights=weights))

    err_before = _calib_error(overconfident, y_cal)
    a, b = fit_temperature_scaling(overconfident, y_cal, lr=0.05, n_iter=1000)
    calibrated = apply_temperature_scaling(overconfident, a, b)
    err_after = _calib_error(calibrated, y_cal)
    assert err_after < err_before, (
        f"temperature scaling後にキャリブレーション誤差が改善するはず: "
        f"before={err_before:.4f} after={err_after:.4f}"
    )
    assert a < 1.0, f"過信を緩和する較正ではa(温度の逆数相当)が1未満になるはず: a={a}"
    print(f"fit_temperature_scaling: キャリブレーション誤差 {err_before:.4f} → {err_after:.4f} "
          f"に改善(a={a:.3f}, b={b:.3f})")

    # renormalize_within_race: 較正後に崩れたレース内合計1の制約を復元できるか確認
    race_ids_cal = [f"rc{i // 4}" for i in range(n_cal)]  # 4頭ずつのレースとみなす
    renorm = renormalize_within_race(calibrated, race_ids_cal)
    for idx in _race_groups(race_ids_cal):
        s = renorm[np.array(idx)].sum()
        assert abs(s - 1.0) < 1e-9, f"再正規化後はレース内合計が1になるはず: {s}"
    print("renormalize_within_race: 較正後もレース内合計1の制約を正しく復元")

    # PDCA#12回帰テスト: 学習ラベルの既定は真の1着(target)。ハナ差の2着(target=0, target_mod=1)は勝ちにならない。
    assert LABEL_KEY == "target", "既定の学習ラベルは真の1着"
    lab_rows = [
        {"race_id": "L1", "race_date": "2025-01-01", "n_past_races": 3, "odds": 2.0, "target": 1, "target_mod": 1},
        {"race_id": "L1", "race_date": "2025-01-01", "n_past_races": 3, "odds": 3.0, "target": 0, "target_mod": 1},  # ハナ差の2着
        {"race_id": "L1", "race_date": "2025-01-01", "n_past_races": 3, "odds": 9.0, "target": 0, "target_mod": 0},
    ]
    _, y_true, _, _ = vectorize(lab_rows, ["n_past_races"])
    _, y_old, _, _ = vectorize(lab_rows, ["n_past_races"], label_key="target_mod")
    assert list(y_true) == [1.0, 0.0, 0.0], y_true
    assert list(y_old) == [1.0, 1.0, 0.0], "旧ラベル(再現用)はハナ差の2着も1"
    print("vectorize: 既定の学習ラベルは真の1着(ハナ差2着は0)、label_key='target_mod'で旧挙動を再現できることを確認")
    print("race_model.py 自己テストすべてOK")
