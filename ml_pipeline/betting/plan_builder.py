#!/usr/bin/env python3
"""公式印（◎○▲★△）と全頭の単勝オッズから、トリガミ回避ダッチング（SAFE_100）の買い目・金額を作る。
ロック時（発走前）に呼ぶ。出力は monitor の ticket_plan 形式（{locked_at, tickets:[{type,numbers,amount}]}）。
α=1（市場そのまま）、λ=1（Harville）。推定オッズは単勝由来で、実払戻とのずれは残る（的中時の元本超えは保証ではない）。
type の対応: fukusho→place、umaren→umaren、wide→wide、fuku3→trio。"""
from __future__ import annotations

import sys

try:
    from betting import probability as pr, strategies as st
except ImportError:  # 直接実行
    import probability as pr
    import strategies as st

TYPE_OUT = {"fukusho": "place", "umaren": "umaren", "wide": "wide", "fuku3": "trio", "tansho": "win"}


def build_plan(win_odds: dict[int, float], marks: dict, cap: float = 1.0, locked_at: str = "") -> dict:
    """marks = {'◎': 馬番, '○': 馬番, '▲': 馬番, '★': 馬番 or None}。他の馬は印なし。"""
    q = pr.win_probs(win_odds)
    tp = pr.ticket_probs(q)
    ctx = {"p": q, "tp": tp, "mp": tp, "est": pr.estimated_odds(tp), "_flags": {}}
    a, b, c = marks["◎"], marks["○"], marks["▲"]
    star = marks.get("★")
    m = {"ranked": [a, b, c], "by_mark": {"☆": star} if star else {}}
    tickets = st.make_safe(cap, star=bool(star))(ctx, m)
    return {"locked_at": locked_at, "method": f"SAFE_{int(round(cap * 100))}",
            "tickets": [{"type": TYPE_OUT[t.type], "numbers": list(t.numbers), "amount": t.amount} for t in tickets]}


def selftest() -> None:
    odds = {1: 2.5, 2: 4.0, 3: 6.0, 4: 9.0, 5: 14.0, 6: 25.0, 7: 40.0}
    plan = build_plan(odds, {"◎": 1, "○": 2, "▲": 3, "★": 5}, locked_at="t")
    total = sum(t["amount"] for t in plan["tickets"])
    assert 0 < total <= 10000 and all(t["amount"] % 100 == 0 for t in plan["tickets"]), plan
    # 的中時の払戻（推定オッズ）が、どの単一の的中でも投資額以上（丸めの余裕として98%）
    q = pr.win_probs(odds)
    est = pr.estimated_odds(pr.ticket_probs(q))
    inv = {"place": "fukusho", "umaren": "umaren", "wide": "wide", "trio": "fuku3"}
    for t in plan["tickets"]:
        pay = t["amount"] * est[inv[t["type"]]][tuple(sorted(t["numbers"]))]
        assert pay >= total * 0.98, (t, pay, total)
    print("plan_builder.py 自己テストOK（金額・100円単位・単一的中での元本超え）")


# 標準買い目 案F（ワイド梯子。持ち主発令 2026-12-02）。印は◎○▲★の4頭、1レース10,000円、全てワイド5点。
LADDER_F = (("◎", "○", 3000), ("◎", "▲", 2500), ("◎", "★", 2000), ("○", "▲", 1500), ("▲", "★", 1000))


def build_plan_ladder(marks: dict, locked_at: str = "") -> dict:
    """案Fの買い目。marks = {'◎','○','▲','★'}（各1頭の馬番）。★が無ければ購入しない（見送り不可の規則）。"""
    need = ("◎", "○", "▲", "★")
    if any(not isinstance(marks.get(k), int) or marks[k] <= 0 for k in need) or len({marks[k] for k in need}) != 4:
        raise ValueError("案F: 印（◎○▲★）が各1頭の正の馬番で揃っていない")
    tickets = [{"type": "wide", "numbers": sorted([marks[a], marks[b]]), "amount": amt} for a, b, amt in LADDER_F]
    assert sum(t["amount"] for t in tickets) == 10000
    return {"locked_at": locked_at, "method": "LADDER_F", "tickets": tickets}


def selftest_ladder() -> None:
    plan = build_plan_ladder({"◎": 7, "○": 6, "▲": 12, "★": 16}, locked_at="t")
    got = {(tuple(t["numbers"]), t["amount"]) for t in plan["tickets"]}
    assert got == {((6, 7), 3000), ((7, 12), 2500), ((7, 16), 2000), ((6, 12), 1500), ((12, 16), 1000)}, got
    assert sum(t["amount"] for t in plan["tickets"]) == 10000 and all(t["type"] == "wide" for t in plan["tickets"])
    try:
        build_plan_ladder({"◎": 7, "○": 6, "▲": 12})
        raise AssertionError("★無しが受理された")
    except ValueError:
        pass
    print("plan_builder.py 案Fの自己テストOK（5点・ワイドのみ・10,000円・★必須）")


if __name__ == "__main__":
    selftest()
    selftest_ladder()
