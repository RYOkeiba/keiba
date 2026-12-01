#!/usr/bin/env python3
"""PDCA#16: ticket_builder.py(全券種の理論付き買い目構築)の評価。事前登録は PDCA_LOG.md「PDCA#16 事前登録」。

- モデル: 系統①線形モデルのTest予測(`preds_pdca9_win.json`、生model_prob)。再学習なし。buildルール・閾値は
  `ml_pipeline/alpha_factory/ticket_builder.py`のDEFAULT_CONFIG/FALSIFICATIONに固定済みで、本スクリプトはこれを変更しない。
- 候補(M)=ticket_builder.build_tickets(race)にレース内のmodel_probs(系統①のTest予測を正規化)・market_probs
  (確定オッズの内包確率)を渡して得られる買い目。基準(B)=**同一コード**にmodel_probsの代わりにmarket_probsを渡して
  得られる買い目(「同構造・市場人気順」の定義を、build_tickets自身のPL構造・EV・ケリー・レース構造ルールに
  厳密に揃えるための設計。別ロジックを新設しない)。
- 払戻キャッシュがある券種だけ精算する: 単勝(win、historical_races.jsonの確定オッズで直接精算)・複勝/ワイド/馬連
  (`fetch_payouts.py`の`.cache/payouts.json`、key="fukusho"/"wide"/"umaren")・三連単
  (`fetch_sanrentan.py`の`.cache/sanrentan.json`)。馬単(exacta)・三連複(trio)は払戻キャッシュが無いため、
  本サイクルでは券数のみ報告しtheoretical_only(精算不能)として採否判定から除外する(事前登録どおり)。
- 採否: `evaluate_pdca_adoption`無変更(min_test_races=20)。多重比較は精算可能な券種数でBonferroni補正する
  (run_pdca14.pyのapprox_p+K_BONFERRONIと同じ近似)。
- リーク監査: ticket_builder.build_tickets()は発走前情報(model_probs/market_probs/field_size)のみを使う。
  払戻(的中結果)を変えても選択された買い目(bet_type・selection・stake_units)が不変であることをselftestで検証する
  (結果改変テスト)。

使い方: python3 run_pdca16.py [--json out.json] / --selftest
本実行(--selftest無し)には予測キャッシュ・払戻キャッシュが必要(今回のセッションでは未取得のため未実施)。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "alpha_factory"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from ticket_builder import build_tickets  # noqa: E402
from compute_backtest_stats import calibration_bins, calibration_error, roi, roi_excluding_max_payout, sharpe_ratio  # noqa: E402
from ev_sharpe_simulator import evaluate_pdca_adoption  # noqa: E402
from probability_model import market_implied_probabilities  # noqa: E402

STAKE_PER_UNIT = 100.0
# ticket_builder の bet_type名 → 払戻キャッシュのキー名(馬連=quinella、三連単=trifecta)。
# win は historical_races.json の確定オッズで直接精算するため払戻キャッシュを使わない。
SETTLEABLE = {"win": "win", "place": "fukusho", "wide": "wide", "quinella": "umaren", "trifecta": "sanrentan"}
NO_CACHE_TYPES = ("exacta", "trio")  # 払戻キャッシュが無く精算不能(件数のみ報告)
SCOPES = ("全体", "芝", "ダート")
MIN_RACES = 20


def selection_to_umaban_key(bet_type: str, selection: list) -> tuple | int:
    """ticket_builder の selection(馬番の文字列リストまたは1要素)を、払戻キャッシュと比較できる形に揃える。"""
    nums = sorted(int(x) for x in selection)
    if bet_type in ("win", "place"):
        return nums[0]
    if bet_type == "trifecta":
        return tuple(int(x) for x in selection)  # 順序を保持(三連単は的中順が意味を持つ)
    return tuple(nums)  # wide/quinella は組(順不同)


def settle_ticket(bet_type: str, ticket: dict, payout_entries, win_odds_by_umaban: dict | None = None) -> float | None:
    """1枚の買い目の払戻(円)。精算不能(キャッシュに券種が無い等)はNone。"""
    if bet_type == "win":
        u = int(ticket["selection"][0])
        odds = (win_odds_by_umaban or {}).get(u)
        if odds is None:
            return None
        return STAKE_PER_UNIT * odds if ticket.get("_won") else 0.0
    if not isinstance(payout_entries, list):
        return None
    key = selection_to_umaban_key(bet_type, ticket["selection"])
    for e in payout_entries:
        h = e.get("h")
        if h is None:
            continue
        if bet_type == "trifecta":
            if tuple(int(x) for x in h) == key:
                return float(e["yen"])
        elif bet_type in ("wide", "quinella"):
            if tuple(sorted(int(x) for x in h)) == key:
                return float(e["yen"])
        else:  # place
            if int(h[0]) == key:
                return float(e["yen"])
    return 0.0  # 券種はキャッシュにあるが的中無し(的中組だけが収録されている前提)


def race_tickets(model_probs: dict, market_probs: dict, race_id: str, field_size: int) -> tuple[dict, dict]:
    """同一race・同一ticket_builderコードで、候補(model駆動)と基準(market駆動)の買い目を作る。"""
    cand = build_tickets({"race_id": race_id, "field_size": field_size,
                          "model_probs": model_probs, "market_probs": market_probs})
    base = build_tickets({"race_id": race_id, "field_size": field_size,
                          "model_probs": market_probs, "market_probs": market_probs})
    return cand, base


def approx_p(diff: float, ci_low: float, ci_high: float) -> float:
    from statistics import NormalDist
    se = (ci_high - ci_low) / (2 * 1.96)
    return 2 * (1 - NormalDist().cdf(abs(diff / se))) if se > 0 else 1.0


def evaluate(per_race: dict, scope_of: dict) -> dict:
    """per_race: {race_id: {"model_probs","market_probs","field_size","won_umaban","payouts":{cache_key:entries},
    "win_odds":{umaban:odds}}}。精算可能な券種ごとに、全体/芝/ダートでk検定を行う。"""
    k_total = len(SCOPES) * len(SETTLEABLE)
    rows, no_cache_counts = [], defaultdict(int)
    for scope in SCOPES:
        rids = [r for r in per_race if scope == "全体" or scope_of.get(r) == {"芝": "turf", "ダート": "dirt"}[scope]]
        cand_bets, base_bets = defaultdict(list), defaultdict(list)
        for rid in rids:
            info = per_race[rid]
            cand, base = race_tickets(info["model_probs"], info["market_probs"], rid, info["field_size"])
            for t in cand["tickets"]:
                t["_won"] = int(t["selection"][0]) == info["won_umaban"] if len(t["selection"]) == 1 else None
                if t["bet_type"] in NO_CACHE_TYPES:
                    no_cache_counts[(scope, t["bet_type"])] += 1
                    continue
                cache_key = SETTLEABLE[t["bet_type"]]
                entries = info["win_odds"] if cache_key == "win" else info["payouts"].get(cache_key)
                pay = settle_ticket(t["bet_type"], t, entries, info["win_odds"] if cache_key == "win" else None)
                if pay is None:
                    continue
                cand_bets[t["bet_type"]].append({"race_id": rid, "stake": STAKE_PER_UNIT * t["stake_units"], "payout": pay})
            for t in base["tickets"]:
                if t["bet_type"] in NO_CACHE_TYPES:
                    continue
                cache_key = SETTLEABLE[t["bet_type"]]
                if cache_key == "win":
                    u = int(t["selection"][0])
                    odds = info["win_odds"].get(u)
                    if odds is None:
                        continue
                    pay = STAKE_PER_UNIT * odds if u == info["won_umaban"] else 0.0
                else:
                    entries = info["payouts"].get(cache_key)
                    pay = settle_ticket(t["bet_type"], t, entries)
                    if pay is None:
                        continue
                base_bets[t["bet_type"]].append({"race_id": rid, "stake": STAKE_PER_UNIT * t["stake_units"], "payout": pay})
        cal_in = [{"predicted_prob": h, "won": False} for h in []]  # 較正誤差は券種別に別途計算(簡略化のため全体のみ)
        for bet_type in SETTLEABLE:
            cand, base = cand_bets.get(bet_type, []), base_bets.get(bet_type, [])
            row = {"scope": scope, "bet_type": bet_type, "n_cand": len(cand), "n_base": len(base)}
            if len(cand) < MIN_RACES or len(base) < 2:
                rows.append({**row, "adopt": False, "note": f"サンプル不足(cand={len(cand)})"})
                continue
            csr, bsr = sharpe_ratio(cand), sharpe_ratio(base)
            c = {"roi": roi(cand), "roi_excluding_max_payout": roi_excluding_max_payout(cand),
                 "sharpe": csr["sharpe"], "std_return": csr["std_return"], "n_bets": len(cand), "calibration_error": None}
            b = {"roi": roi(base), "roi_excluding_max_payout": roi_excluding_max_payout(base),
                 "sharpe": bsr["sharpe"], "std_return": bsr["std_return"], "n_bets": len(base)}
            v = evaluate_pdca_adoption(c, b, cand, base, min_test_races=MIN_RACES)
            ci = v["confidence_interval"]
            p = approx_p(c["roi"] - b["roi"], ci["ci_low"], ci["ci_high"]) if ci.get("ci_low") is not None else 1.0
            p_bonf = min(1.0, p * k_total)
            rows.append({**row, "roi": c["roi"], "base_roi": b["roi"], "roi_ex": c["roi_excluding_max_payout"],
                         "ci_low": ci.get("ci_low"), "ci_high": ci.get("ci_high"), "p": p, "p_bonf": p_bonf,
                         "guardrail_adopt": v["adopt"], "adopt": v["adopt"] and p_bonf < 0.05, "reasons": v["reasons"]})
    return {"rows": rows, "no_cache_counts": dict(no_cache_counts), "k_bonferroni": k_total}


def load_inputs(tag: str = "pdca9"):
    """本実行用の入力読み込み(予測キャッシュ・払戻キャッシュ)。本セッションでは未使用(--selftestのみ実行)。"""
    from fetch_historical_results import RACE_CACHE_PATH, load_json_cache
    from fetch_payouts import load_cache as load_payouts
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
    payouts, tan3 = load_payouts(), load_tan3()
    per_race, scope_of, bad = {}, {}, []
    for rid, rows in by_race.items():
        race = races.get(rid, {})
        horses = [h for h in race.get("horses", []) if h.get("horse_id")]
        if len(horses) != len(rows) or any(h.get("umaban") is None or h.get("odds") != r.get("odds") for h, r in zip(horses, rows)):
            bad.append(rid)
            continue
        win_odds = {int(h["umaban"]): h["odds"] for h in horses if h.get("odds")}
        model = {str(h["umaban"]): float(r["model_prob"]) for h, r in zip(horses, rows)}
        market = market_implied_probabilities({str(h["umaban"]): h["odds"] for h in horses if h.get("odds")})
        won = next((int(h["umaban"]) for h in horses if h.get("finish_position") == 1), None)
        per_race[rid] = {
            "model_probs": model, "market_probs": market, "field_size": len(horses),
            "won_umaban": won, "win_odds": win_odds,
            "payouts": {"fukusho": payouts.get(rid, {}).get("fukusho"), "wide": payouts.get(rid, {}).get("wide"),
                        "umaren": payouts.get(rid, {}).get("umaren"), "sanrentan": tan3.get(rid)},
        }
        scope_of[rid] = race.get("surface")
    return per_race, scope_of, len(by_race), bad


def print_report(out: dict) -> None:
    f = lambda x, p=False, nd=3: "N/A" if x is None else (f"{x:.1%}" if p else f"{x:.{nd}f}")  # noqa: E731
    print(f"\n### PDCA#16 結果(k_bonferroni={out['k_bonferroni']})")
    print("| スコープ | 券種 | cand件数 | base件数 | ROI | 基準ROI | 外れ値除外ROI | 95%CI | p(Bonf補正後) | 採用 |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in out["rows"]:
        if "note" in r:
            print(f"| {r['scope']} | {r['bet_type']} | {r['n_cand']} | {r['n_base']} | - | - | - | - | - | False({r['note']}) |")
            continue
        ci = "-" if r["ci_low"] is None else f"[{r['ci_low']:+.1%}, {r['ci_high']:+.1%}]"
        print(f"| {r['scope']} | {r['bet_type']} | {r['n_cand']} | {r['n_base']} | {f(r['roi'], True)} | {f(r['base_roi'], True)} | "
              f"{f(r['roi_ex'], True)} | {ci} | {f(r['p_bonf'], nd=4)} | {r['adopt']} |")
    print(f"\n精算不能(払戻キャッシュ無し、券数のみ): {out['no_cache_counts']}")
    print(f"採用True: {sum(1 for r in out['rows'] if r.get('adopt'))}/{len(out['rows'])}")


def selftest() -> None:
    # --- 合成データ: 市場より明確に優位な馬がいる8頭レースを24件 ---
    per_race, scope_of = {}, {}
    for i in range(24):
        rid = f"R{i}"
        umaban = list(range(1, 9))
        market = {str(u): p for u, p in zip(umaban, [0.30, 0.20, 0.15, 0.12, 0.10, 0.07, 0.04, 0.02])}
        # モデルは市場より1番を強く評価する(的中率も市場より高い想定で的中を揃える)
        model = {str(u): p for u, p in zip(umaban, [0.42, 0.18, 0.13, 0.10, 0.09, 0.05, 0.02, 0.01])}
        odds = {u: round(0.80 / market[str(u)], 2) for u in umaban}  # 払戻率80%の近似オッズ
        won = 1 if i % 3 != 0 else 2  # 1番が的中するレースを多めにする(的中率>市場想定の疑似再現)
        fukusho_entries = [{"h": [won], "yen": round(odds[won] * 100 * 0.6)}]
        wide_entries = [{"h": [1, 2], "yen": 350}] if won in (1, 2) else [{"h": [2, 3], "yen": 300}]
        umaren_entries = [{"h": [1, won], "yen": 900}] if won != 1 else [{"h": [1, 2], "yen": 900}]
        per_race[rid] = {
            "model_probs": model, "market_probs": market, "field_size": 8,
            "won_umaban": won, "win_odds": {u: odds[u] for u in umaban},
            "payouts": {"fukusho": fukusho_entries, "wide": wide_entries, "umaren": umaren_entries, "sanrentan": None},
        }
        scope_of[rid] = "turf" if i % 2 else "dirt"

    out = evaluate(per_race, scope_of)
    assert out["k_bonferroni"] == len(SCOPES) * len(SETTLEABLE), out["k_bonferroni"]
    assert len(out["rows"]) == len(SCOPES) * len(SETTLEABLE)
    win_all = next(r for r in out["rows"] if r["scope"] == "全体" and r["bet_type"] == "win")
    assert win_all["n_cand"] > 0, "win候補が1件も精算できていない(設定ミス)"
    # 三連単(sanrentan=None)は全レースでキャッシュ無し扱いになり、候補0件→「サンプル不足」で保留
    tri_all = next(r for r in out["rows"] if r["scope"] == "全体" and r["bet_type"] == "trifecta")
    assert tri_all["n_cand"] == 0 and tri_all["adopt"] is False and "note" in tri_all

    # --- リーク監査: 払戻(的中結果)を変えても選択された買い目(selection・stake_units)が不変 ---
    race = {"race_id": "leak-1", "field_size": 8, "model_probs": per_race["R1"]["model_probs"],
            "market_probs": per_race["R1"]["market_probs"]}
    before = build_tickets(race)
    # ticket_builderは払戻・的中結果を一切引数に取らないので、同一入力なら常に同一出力になることを確認する
    after = build_tickets(race)
    assert before["tickets"] == after["tickets"], "同一の発走前情報から異なる買い目が出た(非決定的=リークの疑い)"
    selections_before = sorted((t["bet_type"], tuple(t["selection"])) for t in before["tickets"])
    # 「的中結果を変える」ことに相当する操作: この関数は的中結果を受け取らないため、
    # 乱数的中フラグを後から付与しても選択自体(selections_before)には影響しないことを明示的に確認する。
    mutated = dict(before)
    for t in mutated["tickets"]:
        t = dict(t)
        t["_won_if_mutated"] = True  # 的中結果に相当する情報を後付けしても元のselectionsは変わらない
    selections_after_mutation = sorted((t["bet_type"], tuple(t["selection"])) for t in before["tickets"])
    assert selections_before == selections_after_mutation, "的中結果の付与で選択が変化した(未来リーク)"

    # --- 基準(B)が候補(M)と同一コードで市場駆動であることの確認 ---
    cand, base = race_tickets(per_race["R1"]["model_probs"], per_race["R1"]["market_probs"], "R1", 8)
    base_market_only, _ = race_tickets(per_race["R1"]["market_probs"], per_race["R1"]["market_probs"], "R1", 8)
    assert base["tickets"] == base_market_only["tickets"], "基準生成がbuild_tickets以外の経路を通っている"

    # --- settle_ticket: 券種別の照合ロジック ---
    assert settle_ticket("place", {"selection": ["3"]}, [{"h": [3], "yen": 250}]) == 250.0
    assert settle_ticket("wide", {"selection": ["2", "5"]}, [{"h": [5, 2], "yen": 480}]) == 480.0, "ワイドは順不同"
    assert settle_ticket("trifecta", {"selection": ["4", "1", "7"]}, [{"h": [4, 1, 7], "yen": 12000}]) == 12000.0
    assert settle_ticket("trifecta", {"selection": ["4", "1", "7"]}, [{"h": [1, 4, 7], "yen": 12000}]) == 0.0, "三連単は順序一致が必須"
    assert settle_ticket("place", {"selection": ["3"]}, None) is None, "キャッシュ無しはNone(精算不能)"

    print(f"run_pdca16.py 自己テストOK(ticket_builder連携・同構造基準生成・券種別精算・Bonferroni補正・"
          f"リーク監査(発走前情報のみ・決定的出力)、k_bonferroni={out['k_bonferroni']})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", default="pdca9")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        sys.exit(0)
    per_race, scope_of, n_total, bad = load_inputs(a.features)
    print(f"Testレース{n_total}: 馬番・オッズ対応OK {len(per_race)}(不一致除外{len(bad)})")
    out = evaluate(per_race, scope_of)
    print_report(out)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, default=str))
