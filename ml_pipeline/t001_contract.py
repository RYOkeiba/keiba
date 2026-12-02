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


def primary_comparison(races: list[RaceInput]) -> dict:
    if not races:
        raise ValueError("対象レースが0件")
    diffs = []
    for r in races:
        check_no_leak(r)
        d = race_loss(r.model_probs, r.winner) - race_loss(r.market_probs, r.winner)
        diffs.append(d)
    d = np.asarray(diffs, dtype=float)
    n = len(d)
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    idx = rng.integers(0, n, size=(BOOTSTRAP_B, n))
    boot_means = d[idx].mean(axis=1)
    ci_low, ci_high = (float(x) for x in np.percentile(boot_means, [2.5, 97.5]))
    mean = float(d.mean())
    # 片側 p 値（H1: 平均差 < 0 = モデルが市場より良い）。ブートストラップ平均が 0 以上になった割合（+1 補正）。
    p_one_sided = float((1 + np.count_nonzero(boot_means >= 0.0)) / (BOOTSTRAP_B + 1))
    return {
        "n_races": n,
        "mean_diff_model_minus_market": mean,
        "ci95": [ci_low, ci_high],
        "satisfied": bool(mean < 0 and ci_high < 0),
        "p_one_sided": p_one_sided,
        "diffs": [float(x) for x in d],
    }


def selftest() -> None:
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
