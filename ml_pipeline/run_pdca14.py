#!/usr/bin/env python3
"""PDCA#14: 三連単「2着1頭固定」フォーメーションの検証。事前登録は PDCA_LOG.md「PDCA#14 事前登録」(+補足2つ)。

- 予測: 系統C(`preds_pdca9_win.json`)の**①線形モデル**のTest予測(生model_prob、再学習なし)。ルールは固定で調整パラメータなし。
- 買い目(発走前情報のみ): 2着固定F(人気1〜5位・過去5走以上・勝ち切り率≤0.40・3着内率≥0.40の最大sc)、1着候補A=F以外のモデル上位3、
  3着候補C=F以外のモデル上位6、組(a,F,c) 15点。EVフィルタはHarville近似の合成オッズ(払戻率72.5%)で EV≥1.0 かつ O≥15。
  **実際の三連単払戻は精算にのみ使い、買い目選択・フィルタには使わない**(的中組の払戻は発走後にしか分からない=リーク)。
- 比較: B=同構造を市場人気順・フィルタ無し、M0=モデル順位・フィルタ無し(アブレーション)。主比較は候補が買ったレース集合で行う。
使い方: python3 run_pdca14.py [--json out.json] / --selftest
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import os
import statistics
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from compute_backtest_stats import calibration_bins, calibration_error, roi, roi_excluding_max_payout, sharpe_ratio  # noqa: E402
from ev_sharpe_simulator import evaluate_pdca_adoption  # noqa: E402
from probability_model import market_implied_probabilities  # noqa: E402

PAYOUT_RATE = 0.725        # 三連単の払戻率(控除率27.5%)
STAKE = 100
N_A, N_C = 3, 6            # 1着候補・3着候補の頭数(F以外のモデル/人気上位)
MIN_PAST, MAX_CONV, MIN_TOP3 = 5, 0.40, 0.40
FIXED_MARKET_TOP = 5       # 2着固定馬は人気1〜5位から
EV_MIN = 1.0
SCOPES = ("全体", "芝", "ダート")
MIN_RACES = {"全体": 100, "芝": 50, "ダート": 50}
K_BONFERRONI = 6           # 主検定M1×3スコープ + アブレーションM0×3スコープ


# ── 過去成績(対象日より厳密に前のレースのみ) ─────────────────────────────
def build_history(races: dict) -> dict[str, tuple[list[str], list[int]]]:
    """horse_id → (日付昇順のリスト, 同順の着順)。着順が整数の走のみ。"""
    tmp: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for r in races.values():
        d = r.get("race_date")
        if not d:
            continue
        for h in r.get("horses", []):
            pos = h.get("finish_position")
            if h.get("horse_id") and isinstance(pos, int) and not isinstance(pos, bool):
                tmp[h["horse_id"]].append((d, pos))
    out = {}
    for hid, lst in tmp.items():
        lst.sort()
        out[hid] = ([d for d, _ in lst], [p for _, p in lst])
    return out


def past_stats(hist: dict, horse_id: str, date: str) -> tuple[int, int, int, int]:
    """(n, 1着数, 2着数, 3着数)。date未満(厳密に前)の走のみ。"""
    dates, pos = hist.get(horse_id, ([], []))
    k = bisect.bisect_left(dates, date)
    p = pos[:k]
    return len(p), sum(1 for x in p if x == 1), sum(1 for x in p if x == 2), sum(1 for x in p if x == 3)


# ── 買い目生成 ────────────────────────────────────────────────────────────
def harville(x: dict[int, float], a: int, b: int, c: int) -> float:
    """順序付き3頭の確率(Harville近似)。xは合計1の確率。"""
    d1, d2 = 1 - x[a], 1 - x[a] - x[b]
    if d1 <= 1e-12 or d2 <= 1e-12:
        return 0.0
    return x[a] * x[b] / d1 * x[c] / d2


def choose_fixed(horses: list[dict], date: str, hist: dict) -> int | None:
    """2着固定馬F(馬番)。人気1〜5位 かつ n≥5, 勝ち切り率≤0.40, 3着内率≥0.40 のうち sc=(3着内率−勝率)最大(同点はmodel_prob大、さらに馬番小)。"""
    top5 = sorted(horses, key=lambda h: (h["odds"], h["umaban"]))[:FIXED_MARKET_TOP]
    best = None
    for h in top5:
        n, w, s, t = past_stats(hist, h["horse_id"], date)
        k = w + s + t
        if n < MIN_PAST or k < 1:
            continue
        conv, top3, win = w / k, k / n, w / n
        if conv <= MAX_CONV and top3 >= MIN_TOP3:
            key = (top3 - win, h["p"], -h["umaban"])
            if best is None or key > best[0]:
                best = (key, h["umaban"])
    return best[1] if best else None


def build_formation(horses: list[dict], date: str, hist: dict, order: str, ev_filter: bool) -> list[tuple[int, int, int]] | None:
    """買い目[(1着,2着F,3着)...]。買わない(縮退・フィルタで0点)ならNone。orderは"model"|"market"。"""
    horses = [h for h in horses if h["odds"]]
    f = choose_fixed(horses, date, hist)
    if f is None:
        return None
    others = [h for h in horses if h["umaban"] != f]
    if len(others) < N_C:
        return None
    ranked = sorted(others, key=(lambda h: (-h["p"], h["umaban"])) if order == "model" else (lambda h: (h["odds"], h["umaban"])))
    a_list = [h["umaban"] for h in ranked[:N_A]]
    c_list = [h["umaban"] for h in ranked[:N_C]]
    combos = [(a, f, c) for a in a_list for c in c_list if c != a]
    if ev_filter:
        p = {h["umaban"]: h["p"] for h in horses}
        q = {h["umaban"]: h["q"] for h in horses}
        n0 = len(combos)
        kept = []
        for a, ff, c in combos:
            pm = harville(q, a, ff, c)
            if pm <= 0:
                continue
            odds_syn = PAYOUT_RATE / pm
            ev = harville(p, a, ff, c) * odds_syn
            if ev >= EV_MIN and odds_syn >= n0:
                kept.append((a, ff, c))
        combos = kept
    return combos or None


def settle(combos: list[tuple[int, int, int]], payouts: list[dict]) -> int:
    """100円/点の払戻合計(円)。三連単は順序あり(1着・2着・3着が一致)。"""
    return sum(e["yen"] for combo in combos for e in payouts if tuple(e["h"]) == combo)


# ── 指標 ──────────────────────────────────────────────────────────────────
def roi_excl_top_pct(bets: list[dict], pct: float = 0.01) -> float:
    n_drop = max(1, math.ceil(len(bets) * pct))
    kept = sorted(bets, key=lambda b: -b["payout"])[n_drop:]
    return sum(b["payout"] for b in kept) / sum(b["stake"] for b in kept) if kept else 0.0


def monthly_median_roi(bets: list[dict]) -> float | None:
    by = defaultdict(lambda: [0, 0])
    for b in bets:
        by[b["race_date"][:7]][0] += b["payout"]
        by[b["race_date"][:7]][1] += b["stake"]
    vals = [pay / st for pay, st in by.values() if st > 0]
    return statistics.median(vals) if vals else None


def max_drawdown(bets: list[dict]) -> int:
    """賭けたレースを日付順に並べた累積損益(円)のピークからの最大下落幅。"""
    peak = cum = worst = 0
    for b in sorted(bets, key=lambda b: (b["race_date"], b["race_id"])):
        cum += b["payout"] - b["stake"]
        peak = max(peak, cum)
        worst = max(worst, peak - cum)
    return worst


def max_losing_streak(bets: list[dict]) -> int:
    best = cur = 0
    for b in sorted(bets, key=lambda b: (b["race_date"], b["race_id"])):
        cur = cur + 1 if b["payout"] == 0 else 0
        best = max(best, cur)
    return best


def approx_p(diff: float, ci_low: float, ci_high: float) -> float:
    from statistics import NormalDist
    se = (ci_high - ci_low) / (2 * 1.96)
    return 2 * (1 - NormalDist().cdf(abs(diff / se))) if se > 0 else 1.0


def summarize_bets(bets: list[dict]) -> dict:
    stake = sum(b["stake"] for b in bets)
    return {"n_races": len(bets), "points": stake // STAKE, "roi": roi(bets),
            "roi_ex_top1pct": roi_excl_top_pct(bets), "roi_ex_max": roi_excluding_max_payout(bets),
            "hit": sum(1 for b in bets if b["payout"] > 0) / len(bets), "monthly_median_roi": monthly_median_roi(bets),
            "mdd": max_drawdown(bets), "mdd_per_stake": max_drawdown(bets) / stake, "max_losing_streak": max_losing_streak(bets),
            "avg_points": stake / STAKE / len(bets)}


def judge(cand: list[dict], base: list[dict], cal: float | None, scope: str, label: str) -> dict:
    """候補(cand)と、同一レース集合の基準(base)で採否判定する(事前登録の全条件)。"""
    row = {"scope": scope, "system": label, "n_races": len(cand)}
    if len(cand) < MIN_RACES[scope] or len(cand) < 2:
        return {**row, "adopt": False, "note": f"判定保留(賭けたレース{len(cand)}<{MIN_RACES[scope]})", "cand": summarize_bets(cand) if cand else None}
    cs, bs = summarize_bets(cand), summarize_bets(base)
    csr, bsr = sharpe_ratio(cand), sharpe_ratio(base)
    c = {"roi": cs["roi"], "roi_excluding_max_payout": cs["roi_ex_max"], "sharpe": csr["sharpe"], "std_return": csr["std_return"],
         "n_bets": len(cand), "calibration_error": cal}
    b = {"roi": bs["roi"], "roi_excluding_max_payout": bs["roi_ex_max"], "sharpe": bsr["sharpe"], "std_return": bsr["std_return"], "n_bets": len(base)}
    v = evaluate_pdca_adoption(c, b, cand, base, min_test_races=20)
    ci = v["confidence_interval"]
    p = approx_p(cs["roi"] - bs["roi"], ci["ci_low"], ci["ci_high"]) if ci.get("ci_low") is not None else 1.0
    checks = {
        "guardrail": v["adopt"],
        "roi_ex_top1pct": cs["roi_ex_top1pct"] > bs["roi_ex_top1pct"],
        "monthly_median": (cs["monthly_median_roi"] or 0) > (bs["monthly_median_roi"] or 0),
        "drawdown": cs["mdd_per_stake"] <= 1.5 * bs["mdd_per_stake"],
        "bonferroni": min(1.0, p * K_BONFERRONI) < 0.05,
    }
    return {**row, "cand": cs, "base_same_races": bs, "ci_low": ci.get("ci_low"), "ci_high": ci.get("ci_high"),
            "p": p, "p_bonf": min(1.0, p * K_BONFERRONI), "checks": checks, "adopt": all(checks.values()),
            "reasons": v["reasons"], "std_ratio": (csr["std_return"] / bsr["std_return"]) if csr["std_return"] and bsr["std_return"] else None}


# ── 入出力 ────────────────────────────────────────────────────────────────
def attach_horses(rows: list[dict], race: dict) -> list[dict] | None:
    """予測行に馬番・馬IDを付ける。頭数・オッズが全て一致するレースのみ(不一致はNone)。"""
    horses = [h for h in race.get("horses", []) if h.get("horse_id")]
    if len(horses) != len(rows):
        return None
    out = []
    for h, r in zip(horses, rows):
        if h.get("umaban") is None or h.get("odds") != r.get("odds"):
            return None
        out.append({"umaban": int(h["umaban"]), "horse_id": h["horse_id"], "odds": h.get("odds"),
                    "raw_p": float(r["model_prob"]), "won": h.get("finish_position") == 1})
    return out


def prepare(horses: list[dict]) -> list[dict]:
    """オッズのある馬だけで、レース内正規化したmodel確率pと市場確率qを付ける。"""
    hs = [dict(h) for h in horses if h["odds"]]
    tot = sum(h["raw_p"] for h in hs)
    q = market_implied_probabilities({str(h["umaban"]): h["odds"] for h in hs})
    for h in hs:
        h["p"] = h["raw_p"] / tot
        h["q"] = q[str(h["umaban"])]
    return hs


def run(tag: str = "pdca9") -> dict:
    from fetch_historical_results import RACE_CACHE_PATH, load_json_cache
    from fetch_sanrentan import load_cache as load_tan3
    from run_pdca4 import preds_cache_path
    with open(preds_cache_path(tag, "win", "mod"), encoding="utf-8") as fh:
        cache = json.load(fh)
    models = cache["scopes"]["全レース版"]["models"]
    name = next(k for k in models if k.startswith("①"))
    by_race: dict[str, list[dict]] = {}
    for w in models[name]:
        for r in w["test"]:
            by_race.setdefault(r["race_id"], []).append(r)
    races = load_json_cache(RACE_CACHE_PATH)
    hist = build_history(races)
    tan3 = load_tan3()
    stats = {"test_races": len(by_race), "mapped": 0, "payout_ok": 0}
    per_race = {}
    for rid, rows in by_race.items():
        hs = attach_horses(rows, races.get(rid, {}))
        if hs is None:
            continue
        stats["mapped"] += 1
        pay = tan3.get(rid)
        if not isinstance(pay, list):
            continue
        stats["payout_ok"] += 1
        per_race[rid] = (races[rid], prepare(hs), pay)
    results = []
    for scope in SCOPES:
        sel = {rid: v for rid, v in per_race.items()
               if scope == "全体" or v[0].get("surface") == {"芝": "turf", "ダート": "dirt"}[scope]}
        cal_in = [{"predicted_prob": h["p"], "won": h["won"]} for (_, hs, _) in sel.values() for h in hs]
        cal = calibration_error(calibration_bins(cal_in, n_bins=5)) if cal_in else None
        systems = {"M1": ("model", True), "M0": ("model", False), "B": ("market", False)}
        bets = {k: {} for k in systems}
        for rid, (race, hs, pay) in sel.items():
            date = race["race_date"]
            built = {k: build_formation(hs, date, hist, o, f) for k, (o, f) in systems.items()}
            # 縮退(Fが無い/頭数不足)はFとA/Cの構造がorderに依らないので、M0・B・M1で一致する(M1はフィルタで0点もあり得る)
            for k, combos in built.items():
                if combos:
                    bets[k][rid] = {"race_id": rid, "race_date": date, "stake": STAKE * len(combos), "payout": settle(combos, pay)}
        for label in ("M1", "M0"):
            cand = list(bets[label].values())
            base = [bets["B"][r] for r in bets[label] if r in bets["B"]]
            res = judge(cand, base, cal, scope, label) if base else {"scope": scope, "system": label, "n_races": 0, "adopt": False, "note": "賭け無し"}
            res["base_all_races"] = summarize_bets(list(bets["B"].values())) if bets["B"] else None
            results.append(res)
    return {"meta": stats, "results": results}


def print_report(out: dict) -> None:
    m = out["meta"]
    print(f"Testレース{m['test_races']}、馬番対応OK{m['mapped']}、三連単払戻取得OK{m['payout_ok']}(成功率{m['payout_ok'] / m['test_races']:.1%}、条件≥95%)")
    print("\n| スコープ | 系統 | 賭けレース | 平均点数 | 的中率 | ROI | 基準ROI(同一レース) | 上位1%除外ROI(基準) | 月次ROI中央値(基準) | 最大DD/賭け金(基準) | 最大連敗 | ROI差95%CI | 補正後p | 採否(全条件) |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in out["results"]:
        if "cand" not in r or r["cand"] is None or "base_same_races" not in r:
            print(f"| {r['scope']} | {r['system']} | {r['n_races']} | - | - | - | - | - | - | - | - | - | - | False({r.get('note', '')}) |")
            continue
        c, b = r["cand"], r["base_same_races"]
        ci = "-" if r["ci_low"] is None else f"[{r['ci_low']:+.1%}, {r['ci_high']:+.1%}]"
        mm = lambda x: "N/A" if x is None else f"{x:.1%}"  # noqa: E731
        print(f"| {r['scope']} | {r['system']} | {c['n_races']} | {c['avg_points']:.1f} | {c['hit']:.1%} | {c['roi']:.1%} | {b['roi']:.1%} | "
              f"{c['roi_ex_top1pct']:.1%}({b['roi_ex_top1pct']:.1%}) | {mm(c['monthly_median_roi'])}({mm(b['monthly_median_roi'])}) | "
              f"{c['mdd_per_stake']:.2f}({b['mdd_per_stake']:.2f}) | {c['max_losing_streak']} | {ci} | {r['p_bonf']:.2f} | {r['adopt']} |")
    n_ad = sum(1 for r in out["results"] if r.get("adopt"))
    print(f"\n採用True: {n_ad}/{len(out['results'])}(事前登録の全条件を満たしたもののみ)")


def selftest() -> None:
    # 過去成績: 対象日より厳密に前のみ・整数着順のみ
    races = {"x1": {"race_date": "2024-01-01", "horses": [{"horse_id": "H", "finish_position": 2}]},
             "x2": {"race_date": "2024-02-01", "horses": [{"horse_id": "H", "finish_position": 3}]},
             "x3": {"race_date": "2024-03-01", "horses": [{"horse_id": "H", "finish_position": 1}]},
             "x4": {"race_date": "2024-04-01", "horses": [{"horse_id": "H", "finish_position": None}, {"horse_id": "G", "finish_position": 9}]}}
    hist = build_history(races)
    assert past_stats(hist, "H", "2024-03-01") == (2, 0, 1, 1), "2024-03-01自身は含まない(厳密に前)"
    assert past_stats(hist, "H", "2024-12-31") == (3, 1, 1, 1), "着順が整数でない走は数えない"
    assert past_stats(hist, "Z", "2024-12-31") == (0, 0, 0, 0)
    # Harville: 全順序3頭の確率の合計は1
    x = {1: .4, 2: .3, 3: .2, 4: .1}
    tot = sum(harville(x, a, b, c) for a in x for b in x for c in x if len({a, b, c}) == 3)
    assert abs(tot - 1.0) < 1e-12, tot
    # 2着固定馬と買い目: 8頭立て。馬番1〜8、人気順=馬番順(オッズ2,3,4,5,6,8,10,12)
    odds = [2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0]
    q = market_implied_probabilities({str(i + 1): o for i, o in enumerate(odds)})
    raw = [0.05, 0.30, 0.20, 0.15, 0.12, 0.08, 0.06, 0.04]
    hs = [{"umaban": i + 1, "horse_id": f"h{i + 1}", "odds": odds[i], "raw_p": raw[i]} for i in range(8)]
    tot_raw = sum(raw)
    for i, h in enumerate(hs):
        h["p"], h["q"] = raw[i] / tot_raw, q[str(i + 1)]
    def mk_hist(spec):  # horse_id → (n, w, s, t)の履歴を2023年に作る
        rs, k = {}, 0
        for hid, (n, w, s, t) in spec.items():
            seq = [1] * w + [2] * s + [3] * t + [9] * (n - w - s - t)
            for pos in seq:
                k += 1
                rs[f"r{k}"] = {"race_date": "2023-01-01", "horses": [{"horse_id": hid, "finish_position": pos}]}
        return build_history(rs)
    # h2: n=10 w=1 s=3 t=2 → 勝ち切り1/6≤0.4, 3着内率0.6≥0.4, sc=0.6-0.1=0.5 / h3: n=10 w=1 s=1 t=2 → sc=0.4-0.1=0.3
    # h1: n=10 w=5 s=0 t=0 → 勝ち切り率1.0>0.4で不適格 / h6(人気6位)は人気1〜5位の外で不適格(sc最大でも)
    h = mk_hist({"h1": (10, 5, 0, 0), "h2": (10, 1, 3, 2), "h3": (10, 1, 1, 2), "h6": (10, 0, 5, 4)})
    assert choose_fixed(hs, "2024-01-01", h) == 2, "F=h2(sc最大)、h1は勝ち切り率過大、h6は人気圏外"
    combos = build_formation(hs, "2024-01-01", h, "model", ev_filter=False)
    # モデル順位(F=2を除く): 馬番3(.2),4(.15),5(.12),6(.08),7(.06),8(.04)... 馬番1(.05)は7位 → Aは3,4,5、Cは3,4,5,6,7,1の上位6=3,4,5,1?
    others = sorted([x for x in hs if x["umaban"] != 2], key=lambda z: (-z["p"], z["umaban"]))
    a_exp = [z["umaban"] for z in others[:3]]
    c_exp = [z["umaban"] for z in others[:6]]
    assert a_exp == [3, 4, 5] and c_exp == [3, 4, 5, 6, 7, 1], (a_exp, c_exp)
    assert len(combos) == 15 and all(f == 2 for _, f, _ in combos) and all(a in a_exp and c in c_exp and a != c for a, _, c in combos)
    assert (3, 2, 4) in combos and (3, 2, 3) not in combos
    mkt = build_formation(hs, "2024-01-01", h, "market", ev_filter=False)
    assert {a for a, _, _ in mkt} == {1, 3, 4} and len(mkt) == 15, "Bは人気順(F=2以外の上位3=1,3,4)"
    # Fが無い(h2も不適格にする)・F以外が6頭未満 → None
    assert build_formation(hs, "2024-01-01", mk_hist({"h1": (10, 5, 0, 0)}), "model", False) is None
    assert build_formation(hs[:6], "2024-01-01", h, "model", False) is None, "F以外が5頭<6 → 買わない"
    # EVフィルタ: 市場と同じ確率なら EV=0.725<1 で全て除外(買わない)
    hs_same = [{**z, "p": z["q"]} for z in hs]
    assert build_formation(hs_same, "2024-01-01", h, "model", ev_filter=True) is None
    # モデルが特定の組を強く推す(a=3,F=2,c=5を高評価)ときだけ、その組が残る
    boosted = [{**z, "p": z["q"] * (3.0 if z["umaban"] in (2, 3, 5) else 0.5)} for z in hs]
    s = sum(z["p"] for z in boosted)
    boosted = [{**z, "p": z["p"] / s} for z in boosted]
    kept = build_formation(boosted, "2024-01-01", h, "model", ev_filter=True)
    assert kept is not None and all(set(k) <= {2, 3, 4, 5, 6, 7, 1} for k in kept) and len(kept) < 15, kept
    # 精算: 三連単は順序あり。同着で複数エントリがあれば合算
    pay = [{"h": [3, 2, 4], "yen": 5000}, {"h": [4, 2, 3], "yen": 7000}]
    assert settle([(3, 2, 4)], pay) == 5000 and settle([(4, 2, 3)], pay) == 7000 and settle([(2, 3, 4)], pay) == 0
    assert settle([(3, 2, 4), (4, 2, 3)], pay) == 12000
    # 指標
    bets = [{"race_id": f"r{i}", "race_date": f"2024-0{1 + i // 4}-0{1 + i % 4}", "stake": 1500, "payout": p}
            for i, p in enumerate([0, 0, 0, 30000, 0, 0, 2000, 0])]
    assert abs(roi_excl_top_pct(bets) - 2000 / (1500 * 7)) < 1e-12, "上位1%(ceil→1件)=30000のレースを除外"
    assert max_losing_streak(bets) == 3 and max_drawdown(bets) == 4500, (max_losing_streak(bets), max_drawdown(bets))
    mm = monthly_median_roi(bets)
    assert abs(mm - ((30000 / 6000 + 2000 / 6000) / 2)) < 1e-12, mm
    assert summarize_bets(bets)["avg_points"] == 15.0
    # 縮退: 判定保留
    r = judge(bets, bets, 0.01, "全体", "M1")
    assert not r["adopt"] and "判定保留" in r["note"]
    print("run_pdca14.py 自己テストOK(過去成績・Harville・2着固定・15点構造・EVフィルタ・順序あり精算・指標・判定保留)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        sys.exit(0)
    out = run()
    print_report(out)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, default=str))
