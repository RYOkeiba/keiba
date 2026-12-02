#!/usr/bin/env python3
"""可変資金配分。候補の買い目（type, numbers, 推定確率 p, 推定オッズ odds）に、1レース予算を配る。

方式: equal（均等）/ tilted（印・確率順の傾斜）/ dutching（的中時の払戻を揃える）/ ev_prop（期待値比例）/
      kelly_full / kelly_half / kelly_quarter（ケリー比率による配分。総額もケリーで決める）。
制約: 100円単位、1レース上限10,000円、見送り不可（最低 MIN_STAKE 円は購入）、追い上げ禁止（上限を超えない）。
      総運用資金（bankroll）とレース予算を区別する。ケリー総額 = bankroll × Σf × 係数（上限・下限で丸める）。
複数買い目の相関と確率推定誤差: 独立近似のケリー比率 f=(p·o−1)/(o−1) は、同一レースの買い目が同時に当たる相関と
推定誤差で過大になりやすい。そのため Σf を 1 以下に抑え、係数（1/2、1/4）で縮小する。相関を厳密に扱う全結果の同時最適化はしない（記録）。
"""
from __future__ import annotations

try:
    from betting.tickets import BUDGET, MIN_STAKE, UNIT, Ticket, split_budget
except ImportError:  # 単体実行
    from tickets import BUDGET, MIN_STAKE, UNIT, Ticket, split_budget

METHODS = ("equal", "tilted", "dutching", "ev_prop", "kelly_full", "kelly_half", "kelly_quarter")
KELLY_FRACTION = {"kelly_full": 1.0, "kelly_half": 0.5, "kelly_quarter": 0.25}


def _key(c):
    return (c["type"], tuple(sorted(c["numbers"])))


def kelly_fraction(p: float, odds: float) -> float:
    """1点だけ買う場合のケリー比率（負は0）。"""
    if not odds > 1:
        return 0.0
    return max((p * odds - 1.0) / (odds - 1.0), 0.0)


def allocate(cands: list[dict], method: str, bankroll: float = 1_000_000.0, budget: int = BUDGET) -> list[Ticket]:
    if method not in METHODS:
        raise ValueError(f"未知の配分方式: {method}")
    if not cands:
        raise ValueError("候補が無い（見送りは不可）")
    ranked = sorted(cands, key=lambda c: (-c["p"], _key(c)))
    if method == "equal":
        weights = {_key(c): 1.0 for c in ranked}
        total = budget
    elif method == "tilted":
        weights = {_key(c): 1.0 / (i + 1) for i, c in enumerate(ranked)}
        total = budget
    elif method == "dutching":
        weights = {_key(c): 1.0 / c["odds"] for c in ranked}
        total = budget
    elif method == "ev_prop":
        weights = {_key(c): max(c["p"] * c["odds"], 0.0) for c in ranked}
        total = budget
    else:
        f = {_key(c): kelly_fraction(c["p"], c["odds"]) for c in ranked}
        total_f = sum(f.values())
        if total_f <= 0:  # 期待値が全て負でも見送らない: 確率に比例して最低額を購入
            weights = {_key(c): c["p"] for c in ranked}
            total = MIN_STAKE
        else:
            weights = f
            scaled = min(total_f, 1.0) * KELLY_FRACTION[method] * bankroll
            total = int(max(MIN_STAKE, min(budget, scaled)) // UNIT * UNIT)
    if sum(weights.values()) <= 0:
        weights = {_key(c): 1.0 for c in ranked}
    amounts = split_budget(weights, total)
    return [Ticket(k[0], k[1], v) for k, v in amounts.items()]


def selftest() -> None:
    cands = [{"type": "umaren", "numbers": (1, 2), "p": 0.20, "odds": 6.0},
             {"type": "umaren", "numbers": (1, 3), "p": 0.10, "odds": 12.0},
             {"type": "wide", "numbers": (1, 2), "p": 0.40, "odds": 2.5},
             {"type": "tansho", "numbers": (1,), "p": 0.30, "odds": 3.0}]
    for m in ("equal", "tilted", "dutching", "ev_prop"):
        got = allocate(cands, m)
        assert sum(t.amount for t in got) == 10000 and all(t.amount % 100 == 0 for t in got), m
    eq = {t.key(): t.amount for t in allocate(cands, "equal")}
    assert max(eq.values()) - min(eq.values()) <= 100, "均等は差が100円以内"
    tl = [t.amount for t in sorted(allocate(cands, "tilted"), key=lambda t: -t.amount)]
    assert tl == sorted(tl, reverse=True)
    du = {t.key(): t.amount for t in allocate(cands, "dutching")}
    pays = [du[(c["type"], tuple(c["numbers"]))] / 100 * c["odds"] for c in cands]
    assert max(pays) / min(pays) < 1.15, "ダッチングは的中時の払戻がほぼ揃う"
    cands_pos = [dict(c, odds=c["odds"] * 1.6) for c in cands]
    s_full = sum(t.amount for t in allocate(cands_pos, "kelly_full", bankroll=100_000))
    s_half = sum(t.amount for t in allocate(cands_pos, "kelly_half", bankroll=100_000))
    s_quarter = sum(t.amount for t in allocate(cands_pos, "kelly_quarter", bankroll=100_000))
    assert s_full >= s_half >= s_quarter >= MIN_STAKE and s_full <= BUDGET, (s_full, s_half, s_quarter)
    assert sum(t.amount for t in allocate(cands_pos, "kelly_full", bankroll=10_000_000)) <= BUDGET
    cands_neg = [dict(c, odds=c["odds"] * 0.3) for c in cands]
    got = allocate(cands_neg, "kelly_full")
    assert sum(t.amount for t in got) == MIN_STAKE, "期待値が全て負でも最低額は購入する"
    many = [{"type": "fuku3", "numbers": (1, 2, i), "p": 0.01, "odds": 90.0} for i in range(3, 150)]
    got = allocate(many, "equal")
    assert sum(t.amount for t in got) == 10000 and len(got) <= 100
    for bad in ((cands, "unknown"), ([], "equal")):
        try:
            allocate(*bad)
        except ValueError:
            continue
        raise AssertionError(f"不正な入力が受理された: {bad[1]}")
    print("allocation.py 自己テストOK（均等・傾斜・ダッチング・期待値比例・ケリー、見送り不可・上限・100円単位）")


if __name__ == "__main__":
    selftest()
