#!/usr/bin/env python3
"""馬券戦略。予想印の生成（marks_from_probs）と馬券生成（各戦略）を分離する。◎固定は撤廃（V1 以外は◎に依存しない）。

入力 ctx: {"p": 較正済み勝率, "tp": モデルの券種別確率, "est": 推定オッズ（市場由来・控除率1回）, "mp": 市場の券種別確率}
全戦略: 見送り不可（必ず購入）、1レース上限10,000円、100円単位。EV（期待回収率）は
  EV = p_model(的中) × 推定オッズ = (p_model / p_market) × (1 − 控除率)  を使う（組合せの発走前オッズが無いための推定。精算は実払戻）。
"""
from __future__ import annotations

from itertools import combinations

try:
    from betting.allocation import allocate
    from betting.tickets import BUDGET, Ticket, normalize, split_budget, v1_tickets
except ImportError:
    from allocation import allocate
    from tickets import BUDGET, Ticket, normalize, split_budget, v1_tickets

MARK_ORDER = ("◎", "○", "▲", "△", "☆")  # ☆（★も同義）


def marks_from_probs(p: dict[int, float]) -> dict:
    """確率の上位5頭に ◎○▲△☆ を付ける（同率は馬番の小さい順）。V1 の入力形式（☆・△はリスト）も返す。"""
    order = sorted(p, key=lambda u: (-p[u], u))
    if len(order) < 5:
        raise ValueError("出走頭数が5頭未満（5印を付けられない）")
    top = order[:5]
    return {"ranked": order, "by_mark": dict(zip(MARK_ORDER, top)),
            "v1": {"◎": top[0], "○": top[1], "▲": top[2], "☆": [top[4]], "△": [top[3]]}}


def _pairs(horses): return [tuple(sorted(c)) for c in combinations(horses, 2)]
def _trios(horses): return [tuple(sorted(c)) for c in combinations(horses, 3)]


def _equal(kind, numbers_list, budget=BUDGET):
    amt = split_budget({n: 1.0 for n in numbers_list}, budget)
    return [Ticket(kind, n, a) for n, a in amt.items()]


def s_v1(ctx, m): return v1_tickets(m["v1"])
def s_umaren_box4(ctx, m): return _equal("umaren", _pairs(m["ranked"][:4]))
def s_wide_box4(ctx, m): return _equal("wide", _pairs(m["ranked"][:4]))
def s_trio_box5(ctx, m): return _equal("fuku3", _trios(m["ranked"][:5]))


def s_win_split3(ctx, m):
    top = m["ranked"][:3]
    amt = split_budget({(u,): ctx["p"][u] for u in top}, BUDGET)
    return [Ticket("tansho", n, a) for n, a in amt.items()]


PORTFOLIO_SHARE = (("umaren", 0.50), ("tansho", 0.30), ("wide", 0.15), ("fuku3", 0.05))  # 初期比較仮説（最適解とは決めつけない）


def _portfolio_sets(m):
    top = m["ranked"]
    return {"umaren": _pairs(top[:3]), "tansho": [(u,) for u in top[:2]], "wide": _pairs(top[:3]), "fuku3": _trios(top[:3])}


def s_portfolio(ctx, m):
    sets, out = _portfolio_sets(m), []
    for kind, share in PORTFOLIO_SHARE:
        amt = split_budget({n: ctx["p"][n[0]] if kind == "tansho" else 1.0 for n in sets[kind]}, int(BUDGET * share))
        out += [Ticket(kind, n, a) for n, a in amt.items()]
    return out


def s_odds_link(ctx, m):
    """オッズ連動型: ポートフォリオと同じ券種配分・買い目で、各券種内を推定オッズの逆数に比例（的中時の払戻を揃える）。"""
    sets, out = _portfolio_sets(m), []
    for kind, share in PORTFOLIO_SHARE:
        amt = split_budget({n: 1.0 / ctx["est"][kind][n] for n in sets[kind]}, int(BUDGET * share))
        out += [Ticket(kind, n, a) for n, a in amt.items()]
    return out


def _all_candidates(ctx, m, kinds=("tansho", "umaren", "wide", "fuku3")):
    top = m["ranked"][:5]
    pool = {"tansho": [(u,) for u in top], "umaren": _pairs(top), "wide": _pairs(top), "fuku3": _trios(top)}
    out = []
    for kind in kinds:
        for n in pool[kind]:
            pm, mk = ctx["tp"][kind][n], ctx["mp"][kind][n]
            out.append({"type": kind, "numbers": n, "p": pm, "odds": ctx["est"][kind][n], "ev": pm / mk * (1 - _T[kind])})
    return out


_T = {"tansho": 0.20, "fukusho": 0.20, "umaren": 0.225, "wide": 0.225, "fuku3": 0.25}


def make_ev_select(theta: float, method: str = "ev_prop", max_tickets: int = 8, allow_skip: bool = False):
    def s(ctx, m):
        cands = _all_candidates(ctx, m)
        picked = sorted([c for c in cands if c["ev"] >= theta], key=lambda c: (-c["ev"], c["type"], c["numbers"]))[:max_tickets]
        if allow_skip and not picked:  # 見送り許容版: 閾値を満たす買い目が無ければ購入しない（空を返す）
            ctx.setdefault("_flags", {})["skipped"] = True
            return []
        fallback = not picked  # 閾値を満たす買い目が無くても見送らない: EV 上位3点を購入し、フラグを残す
        if fallback:
            picked = sorted(cands, key=lambda c: (-c["ev"], c["type"], c["numbers"]))[:3]
        ctx.setdefault("_flags", {})["ev_fallback"] = fallback
        return allocate(picked, method)
    return s


def make_alloc(method: str):
    """配分方式の比較: 同じ候補（ポートフォリオの買い目）に、方式だけを変えて配分する。"""
    def s(ctx, m):
        sets = _portfolio_sets(m)
        cands = []
        for kind, _ in PORTFOLIO_SHARE:
            for n in sets[kind]:
                cands.append({"type": kind, "numbers": n, "p": ctx["tp"][kind][n], "odds": ctx["est"][kind][n]})
        return allocate(cands, method, bankroll=ctx.get("bankroll", 1_000_000.0))
    return s


REGISTRY = {
    "V1": (s_v1, "現行方式（◎依存）"),
    "UMAREN_BOX4": (s_umaren_box4, "馬連BOX（上位4頭・6点）"),
    "WIDE_BOX4": (s_wide_box4, "ワイドBOX（上位4頭・6点）"),
    "TRIO_BOX5": (s_trio_box5, "三連複BOX（上位5頭・10点）"),
    "WIN_SPLIT3": (s_win_split3, "単勝分散（上位3頭、確率比例）"),
    "PORTFOLIO": (s_portfolio, "複合 馬連50/単勝30/ワイド15/三連複5（初期比較仮説）"),
    "ODDS_LINK": (s_odds_link, "オッズ連動（ポートフォリオ＋推定オッズ逆比例）"),
}
for _theta in (1.00, 1.05, 1.10, 1.20):
    REGISTRY[f"EV_{int(round(_theta * 100))}"] = (make_ev_select(_theta), f"期待値選別 EV≥{_theta:.2f}（無ければEV上位3点・見送り不可）")
SKIP_ALLOWED = set()  # 見送り（購入なし）を許す戦略。それ以外は見送り不可（従来の基準）
for _theta in (1.00, 1.05, 1.10, 1.20):
    _n = f"EV_SKIP_{int(round(_theta * 100))}"
    REGISTRY[_n] = (make_ev_select(_theta, allow_skip=True), f"期待値選別（見送り許容） EV≥{_theta:.2f}、該当なしなら見送り")
    SKIP_ALLOWED.add(_n)
for _m in ("equal", "tilted", "dutching", "ev_prop", "kelly_full", "kelly_half", "kelly_quarter"):
    REGISTRY[f"ALLOC_{_m}"] = (make_alloc(_m), f"資金配分比較: {_m}（ポートフォリオの買い目）")

# ◎複勝系（持ち主指示 2026-12-02「◎は複勝」）。V1 の単勝◎を複勝◎に置換し、金額分配を再設計した比較群。
def s_v1_fuku(ctx, m):
    return [Ticket("fukusho", t.numbers, t.amount) if t.type == "tansho" else t for t in v1_tickets(m["v1"])]


def _fuku_pool(ctx, m, star=False):
    a, b, c = m["ranked"][:3]
    spec = ([("fukusho", (m["by_mark"]["☆"],))] if star else []) + [("fukusho", (a,)), ("wide", tuple(sorted((a, b)))), ("wide", tuple(sorted((a, c)))),
            ("wide", tuple(sorted((b, c)))), ("umaren", tuple(sorted((a, b)))), ("fuku3", tuple(sorted((a, b, c))))]
    return [{"type": k, "numbers": n, "p": ctx["tp"][k][n], "odds": ctx["est"][k][n]} for k, n in spec]


def make_fuku(method: str, star=False):
    """◎複勝（star=True なら★＝☆の複勝も）＋ワイド3組＋馬連◎○＋三連複◎○▲ に、方式だけ変えて配分する（分配の再設計比較）。"""
    def s(ctx, m):
        return allocate(_fuku_pool(ctx, m, star), method, bankroll=ctx.get("bankroll", 1_000_000.0))
    return s


def s_fuku_tier(ctx, m):
    """階層配分: ◎複勝を土台に3,000円（的中しやすく資金の下支え）、ワイド◎○◎▲に各2,000円、馬連◎○ 1,500、三連複 1,500。"""
    pool = {(c["type"], c["numbers"]): c for c in _fuku_pool(ctx, m)}
    a, b, c3 = m["ranked"][:3]
    w = {("fukusho", (a,)): 3000, ("wide", tuple(sorted((a, b)))): 2000, ("wide", tuple(sorted((a, c3)))): 2000,
         ("umaren", tuple(sorted((a, b)))): 1500, ("fuku3", tuple(sorted((a, b, c3)))): 1500}
    return [Ticket(k[0], k[1], v) for k, v in w.items() if k in pool]


def s_fuku_tier_star(ctx, m):
    """階層配分＋★複勝: ◎複勝2500・★複勝500（◎複勝を500円削って★へ）。他は FUKU_TIER と同じ。"""
    base = {(t.type, t.numbers): t.amount for t in s_fuku_tier(ctx, m)}
    base[("fukusho", (m["ranked"][0],))] -= 500
    base[("fukusho", (m["by_mark"]["☆"],))] = 500
    return [Ticket(k[0], k[1], v) for k, v in base.items()]


REGISTRY["V1_FUKU"] = (s_v1_fuku, "V1の単勝◎→複勝◎（金額はV1のまま）")
REGISTRY["FUKU_TIER"] = (s_fuku_tier, "◎複勝3000＋ワイド2000×2＋馬連1500＋三連複1500（階層配分）")
REGISTRY["FUKU_TIER_STAR"] = (s_fuku_tier_star, "FUKU_TIER＋★複勝500（◎複勝2500）")
for _m in ("equal", "ev_prop", "kelly_half"):
    REGISTRY[f"FUKU_{_m}"] = (make_fuku(_m), f"◎複勝＋ワイド＋馬連＋三連複の6点を {_m} で配分")
    REGISTRY[f"FUKU_STAR_{_m}"] = (make_fuku(_m, star=True), f"◎複勝＋★複勝＋ワイド＋馬連＋三連複の7点を {_m} で配分")


# トリガミ回避配分（持ち主指摘 2026-12-02「当たってもトリガミ」）。
# 買い目の集合を、推定オッズの逆数の和 Σ(1/o) ≤ cap となるように選び（的中確率の高い順に貪欲）、
# 的中時の払戻を揃える（ダッチング）。単一の的中でも払戻 ≈ 予算/Σ(1/o) ≥ 予算/cap となり、cap<1 なら的中=元本超え。
# 推定オッズは単勝由来の推定なので、実払戻とのずれは残る（保証ではない）。
def make_safe(cap: float, star: bool = True, wide_pool: bool = False):
    def s(ctx, m):
        cands = sorted(_fuku_pool(ctx, m, star), key=lambda c: (-c["p"], c["type"], c["numbers"]))
        if wide_pool:  # 拡張プール: ○▲の複勝・ワイド○▲も候補にする
            b, c3 = m["ranked"][1], m["ranked"][2]
            for k, n in (("fukusho", (b,)), ("fukusho", (c3,)), ("wide", tuple(sorted((b, c3))))):
                cands.append({"type": k, "numbers": n, "p": ctx["tp"][k][n], "odds": ctx["est"][k][n]})
            cands.sort(key=lambda c: (-c["p"], c["type"], c["numbers"]))
        picked, acc = [], 0.0
        for c in cands:
            inv = 1.0 / c["odds"]
            if acc + inv <= cap:
                picked.append(c)
                acc += inv
        if not picked:  # 1点も入らない場合は最も確率の高い1点（見送り不可の基準）
            picked = cands[:1]
        return allocate(picked, "dutching", bankroll=ctx.get("bankroll", 1_000_000.0))
    return s


for _cap in (1.15, 1.30):
    REGISTRY[f"SAFE_{int(round(_cap * 100))}"] = (make_safe(_cap), f"トリガミ回避ダッチング Σ(1/o)≤{_cap:.2f}（◎★複勝・ワイド・馬連・三連複から選ぶ）")
for _cap in (1.00, 1.15, 1.30):
    REGISTRY[f"SAFEX_{int(round(_cap * 100))}"] = (make_safe(_cap, wide_pool=True), f"トリガミ回避ダッチング拡張プール Σ(1/o)≤{_cap:.2f}（○▲の複勝・ワイド○▲も候補）")
for _cap in (0.70, 0.85, 1.00):
    REGISTRY[f"SAFE_{int(round(_cap * 100))}"] = (make_safe(_cap), f"トリガミ回避ダッチング Σ(1/o)≤{_cap:.2f}（◎★複勝・ワイド・馬連・三連複から選ぶ）")


def build(name: str, ctx: dict, m: dict) -> list[Ticket]:
    raw = REGISTRY[name][0](ctx, m)
    if not raw and name in SKIP_ALLOWED:
        return []  # 見送り（許容戦略のみ）
    return normalize(raw)


def selftest() -> None:
    try:
        from betting.probability import calibrate, estimated_odds, ticket_probs, win_probs
    except ImportError:
        from probability import calibrate, estimated_odds, ticket_probs, win_probs
    odds = {1: 2.5, 2: 4.0, 3: 6.0, 4: 9.0, 5: 14.0, 6: 25.0, 7: 40.0}
    q = win_probs(odds)
    p = calibrate(q, 0.9)
    ctx = {"p": p, "tp": ticket_probs(p, 0.9), "mp": ticket_probs(q), "est": estimated_odds(ticket_probs(q))}
    m = marks_from_probs(p)
    assert m["by_mark"]["◎"] == 1 and m["ranked"][:5] == [1, 2, 3, 4, 5]
    for name in REGISTRY:
        t = build(name, ctx, m)
        total = sum(x.amount for x in t)
        if name in SKIP_ALLOWED and not t:
            continue
        assert 0 < total <= BUDGET and all(x.amount % 100 == 0 for x in t), (name, total)
        assert len({x.key() for x in t}) == len(t), f"{name}: 重複した買い目"
    # ◎依存: V1 は全買い目が◎を含む。他戦略は◎を含まない買い目を持つ
    v1 = build("V1", ctx, m)
    assert all(1 in x.numbers for x in v1), "V1 は全買い目が◎依存"
    assert any(1 not in x.numbers for x in build("UMAREN_BOX4", ctx, m)), "BOX は◎に依存しない"
    assert any(1 not in x.numbers for x in build("TRIO_BOX5", ctx, m))
    # ポートフォリオの券種別配分が 50/30/15/5 に近い
    port = build("PORTFOLIO", ctx, m)
    share = {}
    for x in port:
        share[x.type] = share.get(x.type, 0) + x.amount
    assert share == {"umaren": 5000, "tansho": 3000, "wide": 1500, "fuku3": 500}, share
    # 期待値選別: 閾値を満たす買い目が無くても見送らない（フォールバックのフラグ）
    ctx2 = dict(ctx, _flags={})
    build("EV_120", ctx2, m)
    assert "ev_fallback" in ctx2["_flags"]
    ctx_flat = {"p": p, "tp": ctx["tp"], "mp": ctx["tp"], "est": ctx["est"]}  # 市場=モデルなら EV<1（控除率分）
    ctx_flat["_flags"] = {}
    assert sum(x.amount for x in build("EV_100", ctx_flat, m)) > 0 and ctx_flat["_flags"]["ev_fallback"] is True
    ctx_s = {"p": p, "tp": ctx["tp"], "mp": ctx["tp"], "est": ctx["est"], "_flags": {}}
    assert build("EV_SKIP_100", ctx_s, m) == [] and ctx_s["_flags"]["skipped"] is True, "見送り許容版は該当なしで見送る"
    try:
        marks_from_probs({1: 0.5, 2: 0.5})
        raise AssertionError("4頭以下で印が付いた")
    except ValueError:
        pass
    print(f"strategies.py 自己テストOK（{len(REGISTRY)}戦略: 予算・100円単位・重複なし・見送り不可・◎依存・ポートフォリオ配分・EVフォールバック）")


if __name__ == "__main__":
    selftest()
