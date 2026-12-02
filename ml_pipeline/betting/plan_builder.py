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


if __name__ == "__main__":
    selftest()
