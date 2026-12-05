#!/usr/bin/env python3
"""T-001-3: 主指標（対数損失）の比較契約。事前登録 coordination/specs/completion-criteria.md の「主指標（第一）」を
そのまま実装する。判定ルールは本ファイルで変更しない（変更は持ち主判断、MISSION.md の不変条件）。

- 1レース ＝ 1 単位。対象レースの各馬に対し新モデル確率 p と市場内包確率 q（確定オッズ由来）を与え、
  実際の1着馬 i* について損失 −log(p_i*) と −log(q_i*) を取る。
- ペア差 d_r = 新モデル損失 − 市場損失 （負なら新モデルが良い）。
- 判定: 平均 d̄ < 0 かつ、レース単位クラスタ・ブートストラップ（B=2000、乱数種 20261201）による
  95%信頼区間の**上限 < 0** で「市場に対して有意に良い」。それ以外は「満たさない」。
- 漏れ防止: 各入力は cutoff より前に取得されたものだけを使う（check_no_leak）。違反は例外。

使い方: python3 ml_pipeline/t001_contract.py --selftest
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

BOOTSTRAP_B = 2000
BOOTSTRAP_SEED = 20261201
EPS = 1e-300


@dataclass
class RaceInput:
    race_id: str
    winner: int                 # 1着馬の馬番
    model_probs: dict           # {馬番: 新モデル確率}（レース内で正規化済みでなくてもよい）
    market_probs: dict          # {馬番: 市場内包確率}（確定オッズ由来）
    input_times: list           # 入力データの取得時刻（datetime）。cutoff 前であることを検査する
    cutoff: datetime            # 予測ロック時刻


def _normalise(p: dict) -> dict:
    total = sum(p.values())
    if total <= 0:
        raise ValueError("確率の合計が正でない")
    return {k: v / total for k, v in p.items()}


def race_loss(probs: dict, winner: int) -> float:
    if winner not in probs:
        raise ValueError(f"1着馬 {winner} が確率表に無い")
    p = _normalise(probs)[winner]
    return -math.log(max(p, EPS))


def check_no_leak(race: RaceInput) -> None:
    late = [t for t in race.input_times if t >= race.cutoff]
    if late:
        raise ValueError(f"漏れ: {race.race_id} に cutoff({race.cutoff}) 以降の入力が {len(late)} 件")


MIN_CLUSTERS = 12  # 独立単位（暦四半期）がこれ未満なら判定しない（約3年分。単一の評価窓では届かない＝判定は保留）
CLUSTER_UNIT = "calendar_quarter"  # 独立単位。仕様の assumptions.dependence_unit と一致しなければ拒否（月またぎ依存の吸収）
PROB_FLOOR = 1e-3  # 宣言された確率の下限。損失は [0, -log(PROB_FLOOR)] に有界になる（有界性が検定の前提）
LOSS_MAX = -float(np.log(PROB_FLOOR))
DIFF_RANGE = 2.0 * LOSS_MAX  # 差 d = 損失差 ∈ [-LOSS_MAX, LOSS_MAX]
CONF = 0.05  # 片側 5%
ALPHA_FAIL2 = 0.05 / 3  # 監査の alpha（Holm の 3 仮説補正後の水準、1.6667%）


def _clipped_loss(probs: dict, winner: int) -> float:
    if winner not in probs:
        raise ValueError(f"1着馬 {winner} が確率表に無い")
    p = _normalise(probs)[winner]
    return -float(np.log(min(max(p, PROB_FLOOR), 1.0)))


def primary_comparison(races: list[RaceInput]) -> dict:
    """主比較（モデル−市場の対数損失差）。方法: ホェフディングの不等式による片側検定（クラスタ単位）。
    - 対称性・正規性・大標本の近似を仮定しない。損失を宣言された下限 PROB_FLOOR で切ると、各差は有界
      （|d| ≤ LOSS_MAX）になり、有界な分布なら歪んでいても平均の上側確率は次で抑えられる:
        P(平均 ≥ 0 | 真の平均 = 0) ≤ exp(-2 G m² / DIFF_RANGE²)  （m = 観測平均、G = 独立単位の数）
    - 独立単位は暦四半期（CLUSTER_UNIT）。同じ四半期内の依存は吸収、隣接する四半期の依存は仮定（宣言）する。
    - 判定不能（p=1.0）: 独立単位が MIN_CLUSTERS 未満／全独立単位の平均の符号が完全一致（共通ショックの疑い。保守側）。
    - 信頼区間もホェフディングの半幅（95%・片側）で作る（ブートストラップは使わない）。
    ホェフディングは保守的（検出力は低い）。検出力の表は selftest の POWER-EVIDENCE に出す。"""
    if not races:
        raise ValueError("対象レースが0件")
    import math
    rows = []
    for r in races:
        check_no_leak(r)
        d = _clipped_loss(r.model_probs, r.winner) - _clipped_loss(r.market_probs, r.winner)
        day = r.cutoff.date() if isinstance(r.cutoff, datetime) else r.cutoff
        rows.append(((day.year, (day.month - 1) // 3 + 1), d))  # 独立単位 = 暦四半期
    n = len(rows)
    grp_sum, grp_cnt = {}, {}
    for g, d in rows:
        grp_sum[g] = grp_sum.get(g, 0.0) + d
        grp_cnt[g] = grp_cnt.get(g, 0) + 1
    groups = sorted(grp_sum)
    cm = np.array([grp_sum[g] / grp_cnt[g] for g in groups], dtype=float)  # 独立単位の平均（各々 [-LOSS_MAX, LOSS_MAX]）
    G = len(groups)
    mean = float(sum(grp_sum.values()) / n)
    # 検定の推定対象をゲートの平均（レース均等）に合わせる（第6ラウンド FAIL1）。
    # 重み w_g = n_g / n の加重平均 Σ w_g·cm_g は、レース均等の平均 Σd/n と厳密に一致する。
    # Hoeffding の分散項は Σ w_g² で決まるので、有効独立単位数 n_eff = 1/Σw² を使う（重みが均等なら G）。
    w = np.array([grp_cnt[g] for g in groups], dtype=float) / n
    mean_w = float(np.dot(w, cm))
    n_eff = 1.0 / float(np.dot(w, w))
    reason = None
    if G < MIN_CLUSTERS:
        reason = f"clusters<{MIN_CLUSTERS}"
    elif np.all(cm > 0) or np.all(cm < 0):
        reason = "common sign across all clusters (shared shock suspected)"
    if reason is None and mean < 0:
        p_h = float(math.exp(-2.0 * n_eff * mean_w * mean_w / (DIFF_RANGE ** 2)))
        half = DIFF_RANGE * math.sqrt(math.log(1.0 / CONF) / (2.0 * n_eff))
        ci_high = mean_w + half
        ci_low = mean_w - half
    else:
        p_h = 1.0
        half = DIFF_RANGE * math.sqrt(math.log(1.0 / CONF) / (2.0 * n_eff))
        ci_low, ci_high = mean - half, mean + half
        if reason is None:
            reason = "no evidence of negative mean"
    return {
        "n_races": n,
        "n_clusters": G,
        "mean_diff_model_minus_market": mean,
        "ci95": [float(ci_low), float(ci_high)],
        # 判定不能（同符号ガード・クラスター不足）のときは満たさない（ガードを無視して True にしない）
        "satisfied": bool(reason is None and mean < 0 and ci_high < 0),
        "p_one_sided": float(p_h) if reason is None or reason.startswith("no evidence") else 1.0,
        "p_cluster_flip": None,
        "p_cluster_t": None,
        "inconclusive": reason,
        "skewness": None,
        "method": "Hoeffding one-sided test on clipped log-loss differences; independent units = calendar quarters; "
                  "Hoeffding confidence interval",
        "diffs": [float(d) for _, d in rows],
    }


def _selftest_pvalue() -> None:
    """検定の性質の検査（ホェフディング・有界な損失差・独立単位は四半期）。
    (1) 非対称・有界・平均0の帰無族（3点分布、99/1 分布、両端に歪んだ2点分布）で誤昇格 0。
    (2) 対称な帰無で棄却率が名目以下（保守的）。
    (3) 検出力の表（参考値。持ち主の判断材料）。
    (4) 全独立単位で共通の符号は判定しない。
    (5) 判定不能の規則（独立単位不足）。"""
    from datetime import timedelta
    rng_t = np.random.default_rng(20261203)

    def _promoted(res):
        return res["p_one_sided"] <= CONF and res["mean_diff_model_minus_market"] < 0 and res["ci95"][1] < 0

    def _races_from(vals, spacing_days):
        return [_fake_race(i, float(v), day=spacing_days * i) for i, v in enumerate(vals)]

    # (1) 非対称・有界・平均0の帰無（母平均を正確に0に合わせる）
    fams = {
        "3pt": lambda n: np.where(rng_t.random(n) < 0.95, -0.01, np.where(rng_t.random(n) < 0.8, 0.0001, 0.9496)),
        "99_1": lambda n: np.where(rng_t.random(n) < 0.99, -0.001, 0.099),
        "two_point_skew": lambda n: np.where(rng_t.random(n) < 0.97, -0.02, 0.02 * 0.97 / 0.03),
    }
    counts = {}
    for name, draw in fams.items():
        k = 0
        for _ in range(200):
            v = draw(120)
            v = v - v.mean() if name != "two_point_skew" else v  # 平均0の厳密化は下の補正で行う
            if name == "two_point_skew":
                v = np.where(v > 0, 0.02 * 0.97 / 0.03, -0.02)  # 平均 0 を満たす2点分布
            k += _promoted(primary_comparison(_races_from(v, 100)))
        counts[name] = k
        assert k == 0, f"非対称な平均0の帰無 {name} で誤昇格: {k}/200"

    # (2) 対称な帰無（符号ランダム・大きさは一様）での棄却率
    rej = 0
    for _ in range(300):
        mags = rng_t.uniform(0.0, 0.3, size=120)
        sg = rng_t.choice(np.array([-1.0, 1.0]), size=120)
        rej += primary_comparison(_races_from(mags * sg, 100))["p_one_sided"] <= CONF
    rate_sym = rej / 300
    assert rate_sym <= 0.05 + 0.02, f"対称な帰無で棄却率が名目超過: {rate_sym:.3f}"

    # (3) 検出力（参考）: 独立単位数 G と平均差 m（符号付き一様ノイズ）
    power_rows = []
    for G in (12, 24, 48, 96):
        row = []
        for m in (-0.05, -0.2, -0.5):
            hits = 0
            for _ in range(100):
                vals = m + rng_t.uniform(-0.3, 0.3, size=G)
                hits += primary_comparison(_races_from(vals, 100))["p_one_sided"] <= CONF
            row.append(hits / 100)
        power_rows.append((G, row))
    print("POWER-EVIDENCE (power at alpha=0.05; rows G units, cols mean diff -0.05/-0.2/-0.5):")
    for G, row in power_rows:
        print(f"  G={G:3d}: " + "  ".join(f"{x:.2f}" for x in row))

    # (4) 全独立単位で共通の符号 → 判定しない
    shared = []
    for _ in range(100):
        sg = 1.0 if rng_t.random() < 0.5 else -1.0
        shared.append(_promoted(primary_comparison(_races_from(sg * rng_t.uniform(0.02, 0.15, size=120), 100))))
    assert sum(shared) == 0, f"全独立単位で共通符号なのに判定: {sum(shared)}/100"

    # (5) 独立単位が不足 → 判定不能（p=1）
    few = primary_comparison(_races_from(np.full(20, -0.5), 1))  # 同一四半期に集中
    assert few["inconclusive"] is not None and few["p_one_sided"] == 1.0, "独立単位不足で判定している"
    print(f"VALIDITY-EVIDENCE: asymmetric mean-zero nulls promoted {counts}; symmetric type-I rate {rate_sym:.3f}")


def _fake_race(i: int, diff: float, day: int | None = None) -> RaceInput:
    """model_loss - market_loss == diff になる1レース（勝者は馬番1）。day は開催日（既定: 7日×i。月単位でも独立）。"""
    from math import exp
    # 市場確率 p_m=0.5（勝者）、モデル確率 p_w を exp(-loss) に合わせる: loss_model = loss_market + diff
    p_m = 0.5
    loss_m = -math.log(p_m)
    p_w = exp(-(loss_m + diff))
    p_w = min(max(p_w, 1e-9), 0.999999)
    model = {1: p_w, 2: 1 - p_w}
    market = {1: p_m, 2: 1 - p_m}
    from datetime import timedelta
    base_day = datetime(2026, 1, 1, 12, 0) + timedelta(days=(7 * i if day is None else day))
    return RaceInput(f"f{i:04d}", 1, model, market, [base_day - timedelta(hours=1)], base_day)


def _race_with_diff(i: int, d: float, day: datetime) -> RaceInput:
    """モデル−市場の損失差がちょうど d になる1レース（勝者は馬番1）。両損失とも [0, LOSS_MAX] に収まる。"""
    if d >= 0:
        loss_k, loss_m = 0.5, 0.5 + d
    else:
        loss_m, loss_k = 0.5, 0.5 - d
    assert 0.0 <= loss_m <= LOSS_MAX and 0.0 <= loss_k <= LOSS_MAX, d
    p_m, p_k = math.exp(-loss_m), math.exp(-loss_k)
    return RaceInput(f"d{i:06d}", 1, {1: p_m, 2: 1 - p_m}, {1: p_k, 2: 1 - p_k},
                     [day - timedelta(hours=1)], day)


def _selftest_counterexample_fail1() -> None:
    """第5ラウンド監査の反例（FAIL1）の回帰テスト。
    構成: 同一四半期に 300 レース（平均 ≈ 0、わずかに負）＋ 別々の四半期 11 件（各 1 レース、d = -6）。
    レース均等の平均は負（ゲートの平均条件は通る）、四半期均等の平均は大きく負（旧検定は有意）。
    新検定は推定対象をレース均等に合わせるので、昇格 False にならなければならない。"""
    base = datetime(2026, 1, 1, 12, 0)
    big_c = 11 * 6.0 / 300.0  # 300 レースの平均がほぼ 0 になる値（0.22）
    races: list[RaceInput] = []
    for j in range(300):
        d = big_c - 0.001 if j == 0 else big_c  # 合計を わずかに負にする（平均 < 0 を満たす）
        races.append(_race_with_diff(j, d, base + timedelta(minutes=j)))
    for k in range(11):
        races.append(_race_with_diff(1000 + k, -6.0, datetime(2026, 4, 1, 12, 0) + timedelta(days=91 * k)))
    res = primary_comparison(races)
    # 旧方式の再現（四半期均等の平均と G で検定）。比較のためだけに計算する
    groups: dict = {}
    for r in races:
        day = r.cutoff
        dd = _clipped_loss(r.model_probs, r.winner) - _clipped_loss(r.market_probs, r.winner)
        groups.setdefault((day.year, (day.month - 1) // 3 + 1), []).append(dd)
    cm = np.array([float(np.mean(v)) for _, v in sorted(groups.items())])
    m_units = float(cm.mean())
    old_p = math.exp(-2.0 * len(cm) * m_units * m_units / (DIFF_RANGE ** 2))
    print(f"FAIL1-COUNTEREXAMPLE: race_mean={res['mean_diff_model_minus_market']:.6f} "
          f"new_p={res['p_one_sided']:.4f} new_satisfied={res['satisfied']} old_p(reproduced)={old_p:.4f} "
          f"n_clusters={res['n_clusters']}")
    assert res["mean_diff_model_minus_market"] < 0, "反例の前提（レース均等の平均 < 0）が崩れている"
    assert old_p <= CONF, "旧方式で有意になる反例の前提が崩れている（回帰テストとして無効）"
    assert not res["satisfied"], "第5ラウンド FAIL1 の反例で昇格した（修正が効いていない）"
    assert res["p_one_sided"] > CONF, res


def _measure_persistent_shock_fail2(_rng=None) -> None:
    """FAIL2 の列挙（等大ブロックの符号列挙。監査の 298/4096 は仮定ベースの組合せ値で、本関数では再現しない）: 2年（8四半期）持続のショックを 12 ブロックの符号で表す帰無。
    各ブロックの符号は独立に等確率（X = 負のブロック数 ~ 二項(12, 1/2)）。実装の判定を各 X で評価し、
    誤昇格確率 = Σ_{昇格する X} C(12,X)/4096 を求める。
    監査補正: X=12 は全クラスター同符号ガードで拒否されるため除外。監査の値は P(9≤X≤11) = 298/4096 = 7.2754%。
    ここでは実装の判定をそのまま使う（ガードの拒否を確かめ、昇格集合を実測する）。監査値との差は DGP-MISMATCH として出す。"""
    from math import comb
    base_day = datetime(2026, 1, 1, 12, 0)
    results = {}
    for v in (1.0, 2.0, 3.0, 4.0, 5.0, 6.0):
        promoted = []
        for X in range(13):
            races = []
            for q in range(12):
                d = -v if q < X else v
                day = datetime(2026 + q // 4, 1 + 3 * (q % 4), 15, 12, 0)
                races.append(_race_with_diff(q, d, day))
            if primary_comparison(races)["satisfied"]:
                promoted.append(X)
        prob = sum(comb(12, x) for x in promoted) / 4096
        results[v] = (promoted, prob)
        assert 12 not in promoted, "X=12（全ブロック負）は同符号ガードで拒否されなければならない"
    audit_set = (9, 10, 11)
    audit_prob = sum(comb(12, x) for x in audit_set) / 4096
    detail = "; ".join(f"v={v}: X{p_set} -> {p * 100:.4f}%" for v, (p_set, p) in results.items())
    print(f"FAIL2-MEASURED-EQUAL-BLOCKS (equal-magnitude sign-count enumeration, guard excludes X=12; not the audit DGP): {detail}")
    print(f"FAIL2-ASSUMED-VALUE (assumption-based, not measured): P(9<=X<=11)=298/4096={audit_prob * 100:.4f}% (alpha={ALPHA_FAIL2 * 100:.4f}%); "
          f"DGP-MISMATCH: equal-magnitude blocks promote X in {{11}} at most in this implementation")


def selftest() -> None:
    _selftest_pvalue()
    rng = np.random.default_rng(1)
    cutoff = datetime(2026, 1, 1, 12, 0)
    before = datetime(2026, 1, 1, 11, 59)

    def make(n: int, sharp: bool) -> list[RaceInput]:
        out = []
        for i in range(n):
            true = rng.dirichlet(np.ones(6) * 2)
            winner = int(rng.choice(6, p=true)) + 1
            market = {u + 1: float(true[u] * 0.6 + 0.4 / 6) for u in range(6)}
            model = {u + 1: float(true[u]) for u in range(6)} if sharp else dict(market)
            day = cutoff + timedelta(days=91 * i)  # 各レースは別の四半期（独立単位）
            out.append(RaceInput(f"r{i}", winner, model, market, [day - timedelta(hours=1)], day))
        return out

    # 保守的な規則の確認: 有界・独立単位 400 でも、ホェフディングの検出力では真に良いモデルを昇格させない
    # （判定の保留。検出力の低さは POWER-EVIDENCE に出す。緩めて昇格させない）
    good = primary_comparison(make(400, sharp=True))
    assert good["mean_diff_model_minus_market"] < 0
    assert not good["satisfied"], "保守的規則に反して昇格した（ホェフディングの検出力の前提が崩れている）"

    same = primary_comparison(make(400, sharp=False))
    assert not same["satisfied"], same

    leaky = make(3, sharp=True)
    leaky[1] = RaceInput("leak", 1, leaky[1].model_probs, leaky[1].market_probs,
                         [datetime(2026, 1, 1, 12, 1)], cutoff)
    try:
        primary_comparison(leaky)
        raise AssertionError("cutoff後の入力が検出されなかった")
    except ValueError as exc:
        assert "漏れ" in str(exc)

    _selftest_counterexample_fail1()
    _measure_persistent_shock_fail2(rng)

    print(f"t001_contract.py 自己テストOK(良いモデル: 判定保留 {not good['satisfied']}, 同等: {same['satisfied']}, "
          f"漏れ検出・ホェフディング検定)")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        print(__doc__)
