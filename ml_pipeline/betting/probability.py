#!/usr/bin/env python3
"""確率エンジン: 確定単勝オッズ → 勝率 → 着順分布 → 券種別の的中確率。

- 勝率 q: 単勝オッズの逆数を正規化（控除率を1回だけ除く。以後の控除率の再計算はしない）。
- 較正 α: p_i ∝ q_i^α（べき乗較正。α=1 は市場そのまま）。
- 着順モデル（2着・3着の条件付き確率）: 1着は p、以降は残りの馬の w_m = p_m^λ に比例。
  λ=1 は Harville、λ<1 は割引 Harville（人気薄の2・3着を厚くする）。
  Plackett–Luce（全ての順位で同じ強さ q^γ）は、1着確率を q^γ の正規化とした λ=1 の Harville と同形になるため、
  「α を較正した Harville（λ=1）」が Plackett–Luce に等しい。比較の軸は (α, λ)。
- 券種別の的中確率: 単勝・複勝（3着内）・馬連（上位2頭の組）・ワイド（組の両方が3着内）・三連複（上位3頭の組）。
- 推定オッズ（期待値用）: 1/p_market × (1 − 控除率)。p_market は α=1, λ=1 の同じモデル。控除率は券種ごとに1回だけ。
  発走前に取得できる組合せオッズが無いため、組合せの期待回収率は「単勝オッズ由来の推定」であり、精算は実払戻で行う。
"""
from __future__ import annotations

import math
from itertools import combinations, permutations

TAKEOUT = {"tansho": 0.20, "fukusho": 0.20, "umaren": 0.225, "wide": 0.225, "fuku3": 0.25}


def win_probs(odds: dict[int, float]) -> dict[int, float]:
    """単勝オッズ（馬番→倍率）から、控除率を1回除いた勝率。"""
    if not odds or any(o is None or not o > 0 for o in odds.values()):
        raise ValueError("オッズが不正（0以下・欠損）")
    inv = {u: 1.0 / o for u, o in odds.items()}
    total = sum(inv.values())
    return {u: v / total for u, v in inv.items()}


def calibrate(q: dict[int, float], alpha: float) -> dict[int, float]:
    if not alpha > 0:
        raise ValueError("alpha は正")
    w = {u: v ** alpha for u, v in q.items()}
    s = sum(w.values())
    return {u: v / s for u, v in w.items()}


def order_probs(p: dict[int, float], lam: float = 1.0) -> dict[tuple[int, int, int], float]:
    """上位3頭の順序 (i, j, k) の確率。1着は p、2・3着は残りの p^λ に比例。"""
    if not lam > 0:
        raise ValueError("lambda は正")
    w = {u: v ** lam for u, v in p.items()}
    total_w = sum(w.values())
    out = {}
    for i in p:
        rest_i = total_w - w[i]
        for j in p:
            if j == i:
                continue
            rest_ij = rest_i - w[j]
            pij = p[i] * w[j] / rest_i
            for k in p:
                if k in (i, j):
                    continue
                out[(i, j, k)] = pij * w[k] / rest_ij
    return out


def ticket_probs(p: dict[int, float], lam: float = 1.0) -> dict[str, dict[tuple[int, ...], float]]:
    """券種別の的中確率。キーは昇順の馬番タプル。馬が3頭未満の場合は ValueError（推測で埋めない）。"""
    if len(p) < 3:
        raise ValueError("出走頭数が3頭未満")
    orders = order_probs(p, lam)
    tansho = {(u,): p[u] for u in p}
    fukusho = {(u,): 0.0 for u in p}
    umaren = {c: 0.0 for c in combinations(sorted(p), 2)}
    wide = {c: 0.0 for c in combinations(sorted(p), 2)}
    fuku3 = {c: 0.0 for c in combinations(sorted(p), 3)}
    for (i, j, k), pr in orders.items():
        for u in (i, j, k):
            fukusho[(u,)] += pr
        umaren[tuple(sorted((i, j)))] += pr
        for pair in combinations(sorted((i, j, k)), 2):
            wide[pair] += pr
        fuku3[tuple(sorted((i, j, k)))] += pr
    return {"tansho": tansho, "fukusho": fukusho, "umaren": umaren, "wide": wide, "fuku3": fuku3}


def estimated_odds(market: dict[str, dict[tuple[int, ...], float]]) -> dict[str, dict[tuple[int, ...], float]]:
    """市場（α=1, λ=1）の的中確率から、控除率を1回だけ反映した推定オッズ（倍）。"""
    return {t: {c: (1.0 - TAKEOUT[t]) / pr for c, pr in d.items() if pr > 0} for t, d in market.items()}


def log_likelihood_top3(p_win: dict[int, float], lam: float, finish: tuple[int, int, int]) -> float:
    """実際の上位3頭の順序の対数尤度（較正・割引の当てはめ用）。"""
    i, j, k = finish
    w = {u: v ** lam for u, v in p_win.items()}
    total_w = sum(w.values())
    a = p_win[i]
    b = w[j] / (total_w - w[i])
    c = w[k] / (total_w - w[i] - w[j])
    return math.log(max(a * b * c, 1e-300))


def selftest() -> None:
    q = win_probs({1: 2.0, 2: 4.0, 3: 8.0, 4: 8.0})
    assert abs(sum(q.values()) - 1) < 1e-12 and q[1] > q[2] > q[3]
    assert abs(q[1] - (0.5 / 1.0)) < 1e-12  # 逆数和=0.5+0.25+0.125+0.125=1.0（控除率0の例）
    p = calibrate(q, 1.0)
    assert all(abs(p[u] - q[u]) < 1e-12 for u in q), "alpha=1 は市場のまま"
    flat = calibrate(q, 0.5)
    assert flat[1] < q[1] and flat[4] > q[4], "alpha<1 は人気薄を厚くする"
    orders = order_probs(p)
    assert abs(sum(orders.values()) - 1) < 1e-12, "順序確率の合計は1"
    tp = ticket_probs(p)
    assert abs(sum(tp["tansho"].values()) - 1) < 1e-12
    assert abs(sum(tp["fukusho"].values()) - 3) < 1e-9, "3着内の合計は3"
    assert abs(sum(tp["umaren"].values()) - 1) < 1e-9, "馬連の合計は1"
    assert abs(sum(tp["fuku3"].values()) - 1) < 1e-9, "三連複の合計は1"
    assert abs(sum(tp["wide"].values()) - 3) < 1e-9, "ワイドの合計は3（1レースに3組が該当）"
    disc = ticket_probs(p, lam=0.7)
    assert disc["fuku3"][(2, 3, 4)] > tp["fuku3"][(2, 3, 4)], "割引Harvilleは人気薄の組を厚くする"
    est = estimated_odds(tp)
    assert abs(est["tansho"][(1,)] - 0.8 / p[1]) < 1e-12, "推定オッズは控除率を1回だけ反映"
    ll = log_likelihood_top3(p, 1.0, (1, 2, 3))
    assert abs(ll - math.log(orders[(1, 2, 3)])) < 1e-12
    for bad in ({}, {1: 0.0, 2: 2.0}, {1: None, 2: 2.0}):
        try:
            win_probs(bad)
        except ValueError:
            continue
        raise AssertionError("不正なオッズが受理された")
    try:
        ticket_probs({1: 0.5, 2: 0.5})
        raise AssertionError("2頭立てが受理された")
    except ValueError:
        pass
    print("probability.py 自己テストOK（勝率・較正・順序確率・券種別確率・推定オッズ・不正入力の拒否）")


if __name__ == "__main__":
    selftest()
