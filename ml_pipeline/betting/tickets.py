#!/usr/bin/env python3
"""買い目の型・正規化・V1 の移植・精算。

制約: 1レース上限10,000円、100円単位、見送り（0円）は不可（必ず購入する）、追い上げ禁止（上限を超えて増やさない）。
V1（現行方式）は coordination/specs/ticket-format.md と monitor/src/lib/ticketFormat.js の配分をそのまま移植し、削除しない。
"""
from __future__ import annotations

from dataclasses import dataclass

BUDGET = 10_000
UNIT = 100
MIN_STAKE = 1_000  # 見送り不可のため、どんなレースでもこの額以上は購入する


@dataclass(frozen=True)
class Ticket:
    type: str          # tansho / fukusho / umaren / wide / fuku3
    numbers: tuple     # 昇順の馬番
    amount: int        # 円（100円単位）

    def key(self):
        return (self.type, self.numbers)


def normalize(tickets: list[Ticket], budget: int = BUDGET) -> list[Ticket]:
    """重複する買い目を合算し、100円単位・予算上限・購入ありを検証する。違反は ValueError（黙って丸めない）。"""
    merged: dict = {}
    for t in tickets:
        nums = tuple(sorted(t.numbers))
        if t.amount <= 0 or t.amount % UNIT:
            raise ValueError(f"金額が不正（100円単位の正の値）: {t}")
        merged[(t.type, nums)] = merged.get((t.type, nums), 0) + t.amount
    out = [Ticket(k[0], k[1], v) for k, v in merged.items()]
    total = sum(t.amount for t in out)
    if not out or total <= 0:
        raise ValueError("見送りは不可（購入が無い）")
    if total > budget:
        raise ValueError(f"1レース上限 {budget} 円を超過: {total}")
    return out


def split_budget(weights: dict, total: int) -> dict:
    """重みに比例して total 円（100円単位）を配る。端数は小数部の大きい順に100円ずつ。合計は total に一致する。
    買い目の数が total/100 を超える場合は、重みの小さいものから外す。"""
    units = total // UNIT
    items = sorted(((k, w) for k, w in weights.items() if w > 0), key=lambda kv: -kv[1])
    if not items:
        raise ValueError("重みが全て0以下")
    items = items[:units]
    s = sum(w for _, w in items)
    raw = {k: w / s * units for k, w in items}
    base = {k: int(v) for k, v in raw.items()}
    rest = units - sum(base.values())
    for k, _ in sorted(raw.items(), key=lambda kv: -(kv[1] - int(kv[1])))[:rest]:
        base[k] += 1
    return {k: v * UNIT for k, v in base.items() if v > 0}


def v1_tickets(marks: dict, budget: int = BUDGET) -> list[Ticket]:
    """V1（現行方式）。marks = {'◎': 馬番, '○': 馬番, '▲': 馬番, '☆': [馬番...], '△': [馬番...]}。
    ワイド◎○ 4,000 / ワイド◎▲ 2,000 / 単勝◎ 1,500 / 三連複 ◎-(○▲)-(○▲☆△) の異なる組を、2,500円を点数で割った単価（100円未満切捨て）。"""
    a, b, c = marks["◎"], marks["○"], marks["▲"]
    last = list(marks.get("☆", [])) + list(marks.get("△", []))
    if len({a, b, c, *last}) != 3 + len(last) or not last:
        raise ValueError("公式印不足（V1 の前提を満たさない）")
    trio = set()
    for partner in (b, c):
        for other in (b, c, *last):
            if other != partner:
                trio.add(tuple(sorted((a, partner, other))))
    stake = (2500 // len(trio) // UNIT) * UNIT
    if stake < UNIT:
        raise ValueError("三連複の点数超過")
    tk = [Ticket("wide", tuple(sorted((a, b))), 4000), Ticket("wide", tuple(sorted((a, c))), 2000),
          Ticket("tansho", (a,), 1500)] + [Ticket("fuku3", t, stake) for t in sorted(trio)]
    return normalize(tk, budget)


def settle(tickets: list[Ticket], payouts: dict) -> tuple[int, list[dict]]:
    """確定払戻（100円あたり）で精算する。払戻表に無い券種・組は不的中。戻り値 = (払戻合計, 買い目ごとの明細)。"""
    total, detail = 0, []
    for t in tickets:
        hit_yen = 0
        for entry in payouts.get(t.type, []):
            if tuple(sorted(entry["h"])) == t.numbers:
                hit_yen = entry["yen"]
                break
        pay = t.amount // UNIT * hit_yen
        total += pay
        detail.append({"type": t.type, "numbers": list(t.numbers), "amount": t.amount, "payout": pay})
    return total, detail


def selftest() -> None:
    marks = {"◎": 1, "○": 2, "▲": 3, "☆": [4], "△": [5]}
    v1 = v1_tickets(marks)
    assert sum(t.amount for t in v1) == 10000 and len(v1) == 8, "V1 は8点・10,000円"
    assert {(t.type, t.numbers): t.amount for t in v1}[("wide", (1, 2))] == 4000
    assert sorted(t.numbers for t in v1 if t.type == "fuku3") == [(1, 2, 3), (1, 2, 4), (1, 2, 5), (1, 3, 4), (1, 3, 5)]
    assert all(t.amount == 500 for t in v1 if t.type == "fuku3")
    pay = {"tansho": [{"h": [1], "yen": 270}], "wide": [{"h": [1, 2], "yen": 220}, {"h": [1, 3], "yen": 500}],
           "fuku3": [{"h": [1, 2, 3], "yen": 1100}]}
    total, detail = settle(v1, pay)
    assert total == 15 * 270 + 40 * 220 + 20 * 500 + 5 * 1100, total
    assert len(detail) == 8
    # 配分: 合計一致・100円単位・重みの順序
    got = split_budget({"a": 3, "b": 2, "c": 1}, 10000)
    assert sum(got.values()) == 10000 and all(v % 100 == 0 for v in got.values()) and got["a"] > got["b"] > got["c"]
    small = split_budget({str(i): 1 for i in range(200)}, 1000)  # 100点を超える買い目 → 10点に絞る
    assert sum(small.values()) == 1000 and len(small) == 10
    # 正規化: 重複の合算、上限超過・0円・100円単位違反・見送りを拒否
    merged = normalize([Ticket("umaren", (2, 1), 500), Ticket("umaren", (1, 2), 300)])
    assert merged == [Ticket("umaren", (1, 2), 800)]
    for bad in ([Ticket("tansho", (1,), 10100)], [Ticket("tansho", (1,), 150)], [Ticket("tansho", (1,), 0)], []):
        try:
            normalize(bad)
        except ValueError:
            continue
        raise AssertionError(f"不正な買い目が受理された: {bad}")
    try:
        v1_tickets({"◎": 1, "○": 2, "▲": 3})
        raise AssertionError("印不足が受理された")
    except ValueError:
        pass
    print("tickets.py 自己テストOK（V1 の移植・精算・配分・正規化・見送り不可・上限）")


if __name__ == "__main__":
    selftest()
