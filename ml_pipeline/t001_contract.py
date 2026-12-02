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
from datetime import datetime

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


MIN_CLUSTERS = 10  # 独立単位（開催日＝カード）がこれ未満なら判定しない


def primary_comparison(races: list[RaceInput]) -> dict:
    """主比較（モデル−市場の対数損失差）。
    独立単位の宣言: 同じ開催日（cutoff の日付）のレースは1つのクラスタ（同じカードの結果は独立とみなさない）。
    p 値: クラスタ単位の片側符号反転置換検定。帰無 H0「クラスタ平均の分布が0を中心に対称」の下では、
    各クラスタの総和の符号を独立に反転しても同じ確率で出る。レース単位の反転・ブートストラップ分布は使わない
    （非対称な帰無や、同一カード内の共通符号で誤昇格する: V10 監査の反例）。
    判定不能（p=1.0、inconclusive を記録）になる条件（誤昇格を防ぐための保守的な規則）:
      (a) 独立単位（クラスタ）が MIN_CLUSTERS 未満
      (b) クラスタ総和が全て同一（分散0。例: 全レースの差が同一値）
      (c) 全クラスタ平均の符号が完全に一致（全カードで同方向。共通の符号・共通ショックの疑い。ヒューリスティック）
    ci95 は同じクラスタ単位のブートストラップ（クラスタを復元抽出）で作る。"""
    if not races:
        raise ValueError("対象レースが0件")
    rows = []
    for r in races:
        check_no_leak(r)
        d = race_loss(r.model_probs, r.winner) - race_loss(r.market_probs, r.winner)
        day = r.cutoff.date() if isinstance(r.cutoff, datetime) else r.cutoff  # 開催日（独立単位）
        rows.append((day, d))
    n = len(rows)
    day_sum, day_cnt = {}, {}
    for day, d in rows:
        day_sum[day] = day_sum.get(day, 0.0) + d
        day_cnt[day] = day_cnt.get(day, 0) + 1
    days = sorted(day_sum)
    sums = np.array([day_sum[x] for x in days], dtype=float)
    cnts = np.array([day_cnt[x] for x in days], dtype=float)
    G = len(days)
    mean = float(sums.sum() / n)
    reason = None
    if G < MIN_CLUSTERS:
        reason = f"clusters<{MIN_CLUSTERS}"
    elif np.ptp(sums) == 0.0:
        reason = "degenerate: cluster sums identical"
    else:
        cm = sums / cnts
        if np.all(cm > 0) or np.all(cm < 0):
            reason = "common sign across all clusters (shared shock suspected)"
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    if reason is None:
        eps = rng.choice(np.array([-1.0, 1.0]), size=(BOOTSTRAP_B, G))
        flip_means = (eps * sums).sum(axis=1) / n
        p_one_sided = float((1 + np.count_nonzero(flip_means <= mean)) / (BOOTSTRAP_B + 1))
    else:
        p_one_sided = 1.0
    idx = rng.integers(0, G, size=(BOOTSTRAP_B, G))
    boot = sums[idx].sum(axis=1) / cnts[idx].sum(axis=1)
    ci_low, ci_high = (float(x) for x in np.percentile(boot, [2.5, 97.5]))
    return {
        "n_races": n,
        "n_clusters": G,
        "mean_diff_model_minus_market": mean,
        "ci95": [ci_low, ci_high],
        "satisfied": bool(mean < 0 and ci_high < 0),
        "p_one_sided": p_one_sided,
        "inconclusive": reason,
        "method": "cluster sign-flip (cluster=race day), one-sided; cluster bootstrap CI",
        "diffs": [float(d) for _, d in rows],
    }


def _selftest_pvalue() -> None:
    """真の差0（対称な差）で p 値が小さく出ないこと、明確な改善で p が小さいこと（符号反転検定）。"""
    null_races = []
    for i in range(200):  # 勝者の対数損失差が ±x で対称（平均0）になる構成
        x = 0.05 + 0.01 * ((i // 2) % 7)  # 対の両方で同じ大きさ（平均が正確に0になる）
        sign = 1 if i % 2 == 0 else -1
        null_races.append(_fake_race(i, sign * x))
    res0 = primary_comparison(null_races)
    assert abs(res0["mean_diff_model_minus_market"]) < 1e-9, "構成の前提（平均0）が崩れている"
    assert res0["p_one_sided"] > 0.3, f"帰無（差0）で p が小さい: {res0['p_one_sided']}"
    import math as _m
    better = [_fake_race(i, -0.1 + 0.25 * _m.sin(i)) for i in range(200)]  # 平均的に良いが符号は混在
    res_b = primary_comparison(better)
    assert res_b["inconclusive"] is None and res_b["p_one_sided"] < 0.01, f"明確な改善で p が大きい: {res_b}"
    same = [_fake_race(i, -0.3) for i in range(200)]  # 全て同一値は分散0で判定しない（保守的）
    assert primary_comparison(same)["inconclusive"] is not None and primary_comparison(same)["p_one_sided"] == 1.0, "分散0が判定されている"
    # 第1種の過誤の実測: 帰無（対称な差）で、片側 5% 検定の棄却率が名目水準を超えないこと。
    # 乱数は固定種。試行ごとに差の大きさと符号を独立に抽出する（帰無: 平均0・対称）。
    trng = np.random.default_rng(20261202)
    trials, rejections = 600, 0
    for _ in range(trials):
        mags = np.abs(trng.normal(0.0, 0.25, size=60)).clip(0.0, 0.6)
        sgn = trng.choice(np.array([-1.0, 1.0]), size=60)
        races = [_fake_race(i, float(m * g)) for i, (m, g) in enumerate(zip(mags, sgn))]
        if primary_comparison(races)["p_one_sided"] <= 0.05:
            rejections += 1
    # 誤昇格の回帰テスト（V10/PR#191 の反例）。判定基準は昇格ゲートと同形（p ≤ 0.05、平均<0、CI上限<0、n=100）。
    def _promoted(res):
        return res["p_one_sided"] <= 0.05 and res["mean_diff_model_minus_market"] < 0 and res["ci95"][1] < 0
    prng = np.random.default_rng(777)
    # (1) 非対称な帰無: 差は 99% で −0.001、1% で +0.099（母平均0）。レースごとに別日（独立）。
    promoted_1 = 0
    for _ in range(500):
        k_pos = prng.random(100) < 0.01
        races = [_fake_race(i, 0.099 if k_pos[i] else -0.001) for i in range(100)]
        promoted_1 += _promoted(primary_comparison(races))
    assert promoted_1 == 0, f"非対称な帰無で誤昇格: {promoted_1}/500"
    # (2) 同一カード内の共通符号: 20 カード×5レース、カードごとに符号 ±1 を独立に抽出（帰無は対称）。
    promoted_2 = 0
    for _ in range(400):
        races = []
        for c in range(20):
            sg = 1.0 if prng.random() < 0.5 else -1.0
            for j in range(5):
                races.append(_fake_race(c * 5 + j, sg * float(prng.uniform(0.02, 0.15)), day=c))
        promoted_2 += _promoted(primary_comparison(races))
    assert promoted_2 / 400 <= 0.08, f"カード内共通符号で誤昇格率が名目超過: {promoted_2}/400"
    # (3) 全レース共通の符号（共通ショック）: 1つの符号を全レースで共有。独立性の前提が崩れるため判定しない。
    promoted_3 = 0
    for _ in range(300):
        sg = 1.0 if prng.random() < 0.5 else -1.0
        races = [_fake_race(i, sg * float(prng.uniform(0.02, 0.15)), day=i // 5) for i in range(100)]
        promoted_3 += _promoted(primary_comparison(races))
    assert promoted_3 == 0, f"全レース共通符号で誤昇格: {promoted_3}/300"
    print(f"FALSE-PROMOTION-EVIDENCE: asymmetric={promoted_1}/500, within-card-common-sign={promoted_2}/400, global-common-sign={promoted_3}/300")
    rate = rejections / trials
    print(f"TYPE-I-EVIDENCE: null rejection rate at alpha=0.05 over {trials} symmetric trials = {rate:.3f}")
    assert rate <= 0.08, f"帰無での棄却率が名目水準を超える: {rate:.3f}"  # 名目 0.05、標準誤差 ~0.009 の約3倍


def _fake_race(i: int, diff: float, day: int | None = None) -> RaceInput:
    """model_loss - market_loss == diff になる1レース（勝者は馬番1）。day は開催日（既定: レースごとに別日＝独立）。"""
    from math import exp
    # 市場確率 p_m=0.5（勝者）、モデル確率 p_w を exp(-loss) に合わせる: loss_model = loss_market + diff
    p_m = 0.5
    loss_m = -math.log(p_m)
    p_w = exp(-(loss_m + diff))
    p_w = min(max(p_w, 1e-9), 0.999999)
    model = {1: p_w, 2: 1 - p_w}
    market = {1: p_m, 2: 1 - p_m}
    from datetime import timedelta
    base_day = datetime(2026, 1, 1, 12, 0) + timedelta(days=(i if day is None else day))
    return RaceInput(f"f{i:04d}", 1, model, market, [base_day - timedelta(hours=1)], base_day)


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
            out.append(RaceInput(f"r{i}", winner, model, market, [before], cutoff))
        return out

    good = primary_comparison(make(400, sharp=True))
    assert good["satisfied"], good
    assert good["mean_diff_model_minus_market"] < 0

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

    print(f"t001_contract.py 自己テストOK(良いモデル: {good['satisfied']}, 同等: {same['satisfied']}, "
          f"漏れ検出・ブートストラップ固定乱数種)")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        print(__doc__)
