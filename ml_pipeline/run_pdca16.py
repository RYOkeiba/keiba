#!/usr/bin/env python3
"""PDCA#16: 全券種の理論付き買い目構築(ticket_builder)の払戻評価。

事前登録は PDCA_LOG.md「PDCA#16 事前登録」を参照。構築ルールは
`alpha_factory/ticket_builder.py` に固定済みで、本スクリプトは評価専用
(ルールの変更・追加はしない)。

- 入力は PDCA#11 と同一: 予測キャッシュ(preds_pdca9、系統は引数で選択)、
  払戻キャッシュ(fetch_payouts の .cache/payouts.json、三連単は
  fetch_sanrentan のキャッシュを payouts にマージしたもの)。
- 候補: ticket_builder がモデル確率から構築した買い目(券種別)。
  単勝のみ確定オッズを実オッズとして渡し、他券種は市場PLフェアオッズ
  (theoretical_only)で選択する。精算は実払戻で行う。
- 基準: 人気順の同構造買い目 = ticket_builder に市場確率をモデル確率と
  して渡した出力(同じ構築ルール・同じ予算)。
- 採否: evaluate_pdca_adoption 無変更(min_test_races=20)。検定は
  券種7 × スコープ3(全体/芝/ダート) = 21。Bonferroni は 0.05/21 で報告。
- 実行環境: 予測・払戻キャッシュのある環境でのみ実行可能(リポジトリには
  キャッシュを含まない)。キャッシュが無い場合はその旨を表示して終了する。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "alpha_factory"))

from ticket_builder import build_tickets  # noqa: E402

UNIT_YEN = 100  # ticket_builder の 1ユニット = 100円
BET_TYPES = ("win", "place", "quinella", "exacta", "wide", "trio", "trifecta")
PAYOUT_KEY = {"win": "tansho", "place": "fukusho", "quinella": "umaren",
              "exacta": "umatan", "wide": "wide", "trio": "sanrenpuku",
              "trifecta": "sanrentan"}
ORDERED = {"exacta", "trifecta"}
SCOPES = ("全体", "芝", "ダート")


def settle(bet_type: str, selection: list[int], payouts_for_race: dict) -> int | None:
    """1点100円あたりの払戻(円)。券種が払戻表に無ければ None(除外)。"""
    entries = payouts_for_race.get(PAYOUT_KEY[bet_type])
    if not entries:
        return None
    total = 0
    for e in entries:
        h = e["h"] if isinstance(e["h"], list) else [e["h"]]
        if bet_type in ORDERED:
            if h == selection:
                total += e["yen"]
        elif set(h) == set(selection):
            total += e["yen"]
    return total


def tickets_for(race_horses: list[dict], use_market: bool) -> list[dict]:
    """ticket_builder で1レース分の買い目を作る。"""
    model = {str(h["umaban"]): h["model_prob"] for h in race_horses}
    win_odds = {str(h["umaban"]): h["odds"] for h in race_horses if h["odds"]}
    if use_market:
        market = {str(h["umaban"]): 1.0 / h["odds"]
                  for h in race_horses if h["odds"]}
        race = {"race_id": "base", "model_probs": market,
                "market_probs": market, "odds": {"win": win_odds}}
    else:
        race = {"race_id": "cand", "model_probs": model,
                "win_odds": win_odds, "odds": {"win": win_odds}}
    out = build_tickets(race)
    tickets = []
    for t in out["tickets"]:
        tickets.append({"bet_type": t["bet_type"],
                        "selection": [int(x) for x in t["selection"]],
                        "stake": t["stake_units"] * UNIT_YEN})
    return tickets


def evaluate(race_horses: dict, payouts: dict, surface_of: dict,
             adopt_fn=None, stats: dict | None = None) -> list[dict]:
    rows = []
    for scope in SCOPES:
        rids = [r for r in race_horses
                if scope == "全体" or surface_of.get(r) == {"芝": "turf", "ダート": "dirt"}[scope]]
        for bet_type in BET_TYPES:
            cand, base, used, dropped = [], [], 0, 0
            for rid in rids:
                hs = [h for h in race_horses[rid] if h["odds"]]
                p = payouts.get(rid)
                if not p or "error" in p or len(hs) < 3:
                    dropped += 1
                    continue
                ct = [t for t in tickets_for(hs, use_market=False)
                      if t["bet_type"] == bet_type]
                bt = [t for t in tickets_for(hs, use_market=True)
                      if t["bet_type"] == bet_type]
                if not ct and not bt:
                    continue
                def settle_all(ts):
                    stake = sum(t["stake"] for t in ts)
                    pay, ok = 0, True
                    for t in ts:
                        s = settle(bet_type, t["selection"], p)
                        if s is None:
                            ok = False
                            break
                        pay += s * (t["stake"] / UNIT_YEN)
                    return (stake, pay) if ok else None
                cs, bs = settle_all(ct), settle_all(bt)
                if cs is None or bs is None:
                    dropped += 1
                    continue
                used += 1
                cand.append({"race_id": rid, "stake": cs[0], "payout": cs[1]})
                base.append({"race_id": rid, "stake": bs[0], "payout": bs[1]})
            row = {"scope": scope, "bet_type": bet_type,
                   "n_races": used, "dropped": dropped}
            if used < 2 or stats is None:
                row["note"] = "レース数不足" if used < 2 else "統計モジュール未読込"
                row["adopt"] = False
                rows.append(row)
                continue
            roi = stats["roi"]
            c_roi, b_roi = roi(cand), roi(base)
            row.update({"roi": c_roi, "base_roi": b_roi,
                        "hit": sum(x["payout"] > 0 for x in cand) / len(cand),
                        "base_hit": sum(x["payout"] > 0 for x in base) / len(base)})
            if adopt_fn is not None:
                csr, bsr = stats["sharpe_ratio"](cand), stats["sharpe_ratio"](base)
                c = {"roi": c_roi,
                     "roi_excluding_max_payout": stats["roi_excluding_max_payout"](cand),
                     "sharpe": csr["sharpe"], "std_return": csr["std_return"],
                     "n_bets": len(cand), "calibration_error": None}
                b = {"roi": b_roi,
                     "roi_excluding_max_payout": stats["roi_excluding_max_payout"](base),
                     "sharpe": bsr["sharpe"], "std_return": bsr["std_return"],
                     "n_bets": len(base)}
                v = adopt_fn(c, b, cand, base, min_test_races=20)
                row["adopt"] = v["adopt"]
                row["reasons"] = v["reasons"]
            rows.append(row)
    return rows


def load_stats():
    from compute_backtest_stats import roi, roi_excluding_max_payout, sharpe_ratio
    from ev_sharpe_simulator import evaluate_pdca_adoption
    return (evaluate_pdca_adoption,
            {"roi": roi, "roi_excluding_max_payout": roi_excluding_max_payout,
             "sharpe_ratio": sharpe_ratio})


def run_selftest() -> int:
    horses = [{"umaban": i, "model_prob": p, "odds": o, "won": i == 2}
              for i, (p, o) in enumerate(
                  [(0.30, 2.6), (0.22, 5.0), (0.16, 7.5), (0.11, 12.0),
                   (0.08, 18.0), (0.06, 25.0), (0.04, 40.0), (0.03, 55.0)],
                  start=1)]
    payouts = {"R1": {"tansho": [{"h": [2], "yen": 500}],
                      "fukusho": [{"h": [2], "yen": 210}, {"h": [1], "yen": 150},
                                  {"h": [3], "yen": 260}],
                      "umaren": [{"h": [1, 2], "yen": 620}],
                      "wide": [{"h": [1, 2], "yen": 380}]}}
    assert settle("win", [2], payouts["R1"]) == 500
    assert settle("quinella", [2, 1], payouts["R1"]) == 620
    assert settle("exacta", [2, 1], payouts["R1"]) is None
    rows = evaluate({"R1": horses}, payouts, {"R1": "turf"})
    assert rows and all("bet_type" in r for r in rows)
    print(f"run_pdca16 selftest: PASS (rows={len(rows)})")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--features", default="pdca9")
    ap.add_argument("--label", choices=["win", "mod"], default="win")
    ap.add_argument("--hist-label", choices=["win", "mod"], default="win")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    if a.selftest:
        return run_selftest()
    try:
        from run_pdca11 import load_inputs
        race_horses, payouts, surface_of, n_total, _ = load_inputs(
            a.features, a.label, a.hist_label)
    except Exception as e:
        print(f"PDCA#16: 実行できません({type(e).__name__}: {e})。"
              "予測・払戻キャッシュのある環境で実行してください。")
        return 3
    adopt_fn, stats = load_stats()
    rows = evaluate(race_horses, payouts, surface_of, adopt_fn, stats)
    adopted = [r for r in rows if r.get("adopt")]
    print(f"PDCA#16 結果: 検定 {len(rows)} 件、採用 {len(adopted)} 件"
          f"(Bonferroni 0.05/{len(rows)})")
    for r in rows:
        if "roi" in r:
            print(f"  {r['scope']} {r['bet_type']}: ROI {r['roi']:.1f}% "
                  f"(基準 {r['base_roi']:.1f}%) n={r['n_races']} adopt={r.get('adopt')}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
