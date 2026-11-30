#!/usr/bin/env python3
"""PDCA#11: 券種拡張(複勝・ワイド・馬連)の評価。事前登録は PDCA_LOG.md「PDCA#11 事前登録」を参照。

- モデル: ①市場オフセット残差線形モデルのTest予測(`preds_pdca9.json`、生model_prob)。再学習なし。
- 買い目ロジックは固定(調整パラメータなし、Valid未使用)。ルールA=本命1点、ルールB=分散(複勝上位3頭/軸流し3点)。
- 順位: モデル順位=model_prob降順、市場順位=確定オッズ昇順(同率は馬番昇順)。オッズ欠損馬は両順位から除外。
- 払戻は `fetch_payouts.py` のキャッシュ(`.cache/payouts.json`)。予測行→馬番の対応は
  historical_races.jsonの馬の並び(cache_to_feature_rowsと同順)で復元し、各レースでオッズ列・勝敗列が
  一致したレースだけ使う(不一致は除外して報告)。
- 採否: evaluate_pdca_adoption無変更(min_test_races=20)。較正誤差は勝率の較正誤差(該当スコープ)。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from ev_sharpe_simulator import evaluate_pdca_adoption  # noqa: E402
from compute_backtest_stats import calibration_bins, calibration_error, roi, roi_excluding_max_payout, sharpe_ratio  # noqa: E402

STAKE_PER_POINT = 100
TICKETS = ("fukusho", "wide", "umaren")
RULES = ("A", "B")
SCOPES = ("全体", "芝", "ダート")


def rank_horses(horses: list[dict], key: str) -> list[int]:
    """馬番を順位順に返す。key='model'→model_prob降順、'market'→odds昇順(同率は馬番昇順)。"""
    if key == "model":
        order = sorted(horses, key=lambda h: (-h["model_prob"], h["umaban"]))
    else:
        order = sorted(horses, key=lambda h: (h["odds"], h["umaban"]))
    return [h["umaban"] for h in order]


def build_tickets(ticket: str, rule: str, ranked: list[int]) -> list[list[int]] | None:
    """買い目(馬番のリストのリスト)。頭数不足ならNone(そのレースは両側から除外)。"""
    if ticket == "fukusho":
        n = 1 if rule == "A" else 3
        return [[u] for u in ranked[:n]] if len(ranked) >= n else None
    if rule == "A":
        return [ranked[:2]] if len(ranked) >= 2 else None
    return [[ranked[0], r] for r in ranked[1:4]] if len(ranked) >= 4 else None


def settle(ticket: str, picks: list[list[int]], payouts: dict) -> int | None:
    """100円/点で買ったときの払戻合計(円)。払戻表に券種が無ければNone(除外)。"""
    entries = payouts.get(ticket)
    if not entries:
        return None
    total = 0
    for pick in picks:
        for e in entries:
            if (ticket == "fukusho" and e["h"] == pick) or (ticket != "fukusho" and set(e["h"]) == set(pick)):
                total += e["yen"]
    return total


def attach_umaban(pred_rows: list[dict], race: dict) -> list[dict] | None:
    """予測行に馬番を付ける。頭数・馬の並び・オッズが全て一致する場合のみ(不一致はNone)。
    勝敗は target_mod ではなく実際の1着(finish_position==1)を使う: target_modは「タイム差0.0秒」も
    勝ちとみなす(ハナ・アタマ差の2着も1扱い、Testの約19%のレースで複数馬が1)ため、的中率・較正に不適
    (PDCA_LOG「PDCA#11 発見」参照)。1着の取り違えが無いことは target_mod>=1着 で検証する。"""
    horses = [h for h in race.get("horses", []) if h.get("horse_id")]
    if len(horses) != len(pred_rows):
        return None
    out = []
    for h, r in zip(horses, pred_rows):
        won = h.get("finish_position") == 1
        if h.get("umaban") is None or h.get("odds") != r.get("odds") or (won and not r["target_mod"]):
            return None
        out.append({"umaban": int(h["umaban"]), "model_prob": float(r["model_prob"]),
                    "odds": h.get("odds"), "won": won})
    return out


def evaluate(race_horses: dict, payouts: dict, surface_of: dict) -> tuple[list[dict], dict]:
    """race_horses: {race_id: [{umaban, model_prob, odds, won}]}。18検定の結果行と除外統計を返す。"""
    rows, excl = [], {}
    for scope in SCOPES:
        rids = [r for r in race_horses
                if scope == "全体" or surface_of.get(r) == {"芝": "turf", "ダート": "dirt"}[scope]]
        cal_in = [{"predicted_prob": h["model_prob"], "won": h["won"]} for r in rids for h in race_horses[r]]
        cal = calibration_error(calibration_bins(cal_in, n_bins=5)) if cal_in else None
        for ticket in TICKETS:
            for rule in RULES:
                cand, base, used, dropped = [], [], 0, 0
                for rid in rids:
                    hs = [h for h in race_horses[rid] if h["odds"]]
                    p = payouts.get(rid)
                    if not p or "error" in p:
                        dropped += 1
                        continue
                    pm = build_tickets(ticket, rule, rank_horses(hs, "model"))
                    pk = build_tickets(ticket, rule, rank_horses(hs, "market"))
                    if pm is None or pk is None:
                        dropped += 1
                        continue
                    ym, yk = settle(ticket, pm, p), settle(ticket, pk, p)
                    if ym is None or yk is None:
                        dropped += 1
                        continue
                    used += 1
                    cand.append({"race_id": rid, "stake": STAKE_PER_POINT * len(pm), "payout": ym})
                    base.append({"race_id": rid, "stake": STAKE_PER_POINT * len(pk), "payout": yk})
                row = {"scope": scope, "ticket": ticket, "rule": rule, "n_races": used, "dropped": dropped}
                if used < 2:
                    rows.append({**row, "adopt": False, "note": "レース数不足"})
                    continue
                bsr, csr = sharpe_ratio(base), sharpe_ratio(cand)
                b = {"roi": roi(base), "roi_excluding_max_payout": roi_excluding_max_payout(base),
                     "sharpe": bsr["sharpe"], "std_return": bsr["std_return"], "n_bets": len(base)}
                c = {"roi": roi(cand), "roi_excluding_max_payout": roi_excluding_max_payout(cand),
                     "sharpe": csr["sharpe"], "std_return": csr["std_return"], "n_bets": len(cand),
                     "calibration_error": cal}
                v = evaluate_pdca_adoption(c, b, cand, base, min_test_races=20)
                ci = v["confidence_interval"]
                rows.append({**row, "hit": sum(x["payout"] > 0 for x in cand) / len(cand), "roi": c["roi"],
                             "roi_ex": c["roi_excluding_max_payout"], "base_roi": b["roi"],
                             "base_hit": sum(x["payout"] > 0 for x in base) / len(base),
                             "std_ratio": (csr["std_return"] / bsr["std_return"]) if csr["std_return"] and bsr["std_return"] else None,
                             "ci_low": ci.get("ci_low"), "ci_high": ci.get("ci_high"), "sharpe": csr["sharpe"],
                             "cal": cal, "adopt": v["adopt"], "reasons": v["reasons"]})
    return rows, excl


def load_inputs(tag: str = "pdca9", label: str = "mod", hist: str = "mod"):
    from fetch_historical_results import RACE_CACHE_PATH, load_json_cache
    from fetch_payouts import load_cache
    from run_pdca4 import preds_cache_path
    with open(preds_cache_path(tag, label, hist), encoding="utf-8") as fh:  # 学習ラベル別(旧=preds_<tag>.json、新=preds_<tag>_win.json)
        c = json.load(fh)
    models = c["scopes"]["全レース版"]["models"]
    name = next(k for k in models if k.startswith("①"))
    by_race: dict[str, list[dict]] = {}
    for w in models[name]:
        for r in w["test"]:
            by_race.setdefault(r["race_id"], []).append(r)
    races = load_json_cache(RACE_CACHE_PATH)
    race_horses, bad_map = {}, []
    for rid, rows in by_race.items():
        hs = attach_umaban(rows, races.get(rid, {}))
        if hs is None:
            bad_map.append(rid)
        else:
            race_horses[rid] = hs
    return race_horses, load_cache(), {r: v.get("surface") for r, v in races.items()}, len(by_race), bad_map


def print_report(rows: list[dict], n_total: int, n_mapped: int, n_payout_ok: int) -> None:
    f = lambda x, p=False, nd=3: "N/A" if x is None else (f"{x:.1%}" if p else f"{x:.{nd}f}")  # noqa: E731
    print(f"\n### PDCA#11 結果(Testレース{n_total}、馬番対応OK{n_mapped}、払戻取得OK{n_payout_ok}、k={len(rows)})")
    print("| スコープ | 券種 | ルール | レース数(除外) | 的中率(基準) | ROI | 基準ROI | 外れ値除外ROI | STD比 | 95%CI | 較正誤差 | 採用 |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        if "note" in r:
            print(f"| {r['scope']} | {r['ticket']} | {r['rule']} | {r['n_races']}({r['dropped']}) | - | - | - | - | - | - | - | False({r['note']}) |")
            continue
        ci = "-" if r["ci_low"] is None else f"[{r['ci_low']:+.1%}, {r['ci_high']:+.1%}]"
        print(f"| {r['scope']} | {r['ticket']} | {r['rule']} | {r['n_races']}({r['dropped']}) | {f(r['hit'], True)}({f(r['base_hit'], True)}) | "
              f"{f(r['roi'], True)} | {f(r['base_roi'], True)} | {f(r['roi_ex'], True)} | {f(r['std_ratio'], nd=2)}x | {ci} | {f(r['cal'], nd=4)} | {r['adopt']} |")
    print(f"\n採用True: {sum(1 for r in rows if r.get('adopt'))}/{len(rows)}、ROI>基準ROIかつROI>100%: "
          f"{sum(1 for r in rows if r.get('roi') and r['roi'] > 1.0 and r['roi'] > r['base_roi'])}/{len(rows)}")


def selftest() -> None:
    hs = [{"umaban": 3, "model_prob": 0.4, "odds": 5.0, "won": False}, {"umaban": 1, "model_prob": 0.4, "odds": 2.0, "won": True},
          {"umaban": 7, "model_prob": 0.15, "odds": 4.0, "won": False}, {"umaban": 9, "model_prob": 0.05, "odds": 9.0, "won": False},
          {"umaban": 5, "model_prob": 0.0, "odds": None, "won": False}]
    hs_odds = [h for h in hs if h["odds"]]
    assert rank_horses(hs_odds, "model") == [1, 3, 7, 9], "同率は馬番昇順(1が3より先)"
    assert rank_horses(hs_odds, "market") == [1, 7, 3, 9]
    assert build_tickets("fukusho", "A", [1, 3, 7, 9]) == [[1]]
    assert build_tickets("fukusho", "B", [1, 3, 7, 9]) == [[1], [3], [7]]
    assert build_tickets("wide", "A", [1, 3, 7, 9]) == [[1, 3]]
    assert build_tickets("umaren", "B", [1, 3, 7, 9]) == [[1, 3], [1, 7], [1, 9]]
    assert build_tickets("wide", "B", [1, 3, 7]) is None and build_tickets("fukusho", "B", [1, 3]) is None
    p = {"fukusho": [{"h": [1], "yen": 120}, {"h": [7], "yen": 300}, {"h": [3], "yen": 500}],
         "wide": [{"h": [1, 7], "yen": 400}, {"h": [3, 1], "yen": 800}], "umaren": [{"h": [1, 3], "yen": 1500}]}
    assert settle("fukusho", [[1]], p) == 120 and settle("fukusho", [[1], [3], [7]], p) == 920
    assert settle("wide", [[1, 3]], p) == 800, "ワイドは順不同の組"
    assert settle("wide", [[1, 3], [1, 7], [1, 9]], p) == 1200
    assert settle("umaren", [[3, 1]], p) == 1500 and settle("umaren", [[1, 9]], p) == 0
    assert settle("wide", [[1, 3]], {"fukusho": p["fukusho"]}) is None, "券種なし→除外"
    race = {"horses": [{"horse_id": "a", "umaban": 3, "odds": 5.0, "finish_position": 2},
                       {"horse_id": "b", "umaban": 1, "odds": 2.0, "finish_position": 1},
                       {"horse_id": None, "umaban": 99, "odds": 1.0, "finish_position": 3}]}
    rows = [{"odds": 5.0, "target_mod": 0, "model_prob": 0.4}, {"odds": 2.0, "target_mod": 1, "model_prob": 0.6}]
    m = attach_umaban(rows, race)
    assert [x["umaban"] for x in m] == [3, 1] and m[1]["won"] and not m[0]["won"]
    near = [{**rows[0], "target_mod": 1}, rows[1]]  # ハナ差の2着がtarget_mod=1でも、wonは実際の1着のみ
    assert [x["won"] for x in attach_umaban(near, race)] == [False, True]
    assert attach_umaban([{**rows[0], "odds": 6.0}, rows[1]], race) is None, "オッズ不一致は除外"
    assert attach_umaban(rows[:1], race) is None, "頭数不一致は除外"
    # 合成24レースで18検定が回り、除外が数えられる
    rh, py, surf = {}, {}, {}
    for i in range(24):
        rid = f"R{i}"
        rh[rid] = [{"umaban": u, "model_prob": q, "odds": o, "won": u == 1}
                   for u, q, o in ((1, .4, 2.0), (2, .3, 4.0), (3, .2, 8.0), (4, .1, 16.0))]
        py[rid] = {"fukusho": [{"h": [1], "yen": 110}, {"h": [2], "yen": 150}], "wide": [{"h": [1, 2], "yen": 300}],
                   "umaren": [{"h": [1, 2], "yen": 500}]} if i else {"error": "x"}
        surf[rid] = "turf" if i % 2 else "dirt"
    res, _ = evaluate(rh, py, surf)
    assert len(res) == 18 and all(r["dropped"] >= 0 for r in res)
    whole = [r for r in res if r["scope"] == "全体" and r["ticket"] == "fukusho" and r["rule"] == "A"][0]
    assert whole["n_races"] == 23 and whole["dropped"] == 1 and abs(whole["roi"] - 1.10) < 1e-9, whole
    print("run_pdca11.py 自己テストOK(順位・買い目・払戻計算・除外・馬番対応・18検定)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", default="pdca9")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--label", choices=["win", "mod"], default="mod", help="予測キャッシュの学習ラベル(#11報告値=mod、PDCA#12再評価=win)")
    ap.add_argument("--hist-label", choices=["win", "mod"], default="mod", help="予測キャッシュの履歴特徴量ラベル(#11報告値=mod、PDCA#13のD=win)")
    ap.add_argument("--json")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        sys.exit(0)
    race_horses, payouts, surface_of, n_total, bad_map = load_inputs(a.features, a.label, a.hist_label)
    ok_ids = [r for r in race_horses if r in payouts and "error" not in payouts[r]]
    print(f"Testレース{n_total}: 馬番対応OK {len(race_horses)}(不一致除外{len(bad_map)})、払戻取得OK {len(ok_ids)}")
    cov = len([r for r in payouts if "error" not in payouts[r]]) / n_total
    print(f"払戻取得成功率(対{n_total}): {cov:.1%}(事前登録の条件: ≥95%)")
    rows, _ = evaluate(race_horses, payouts, surface_of)
    print_report(rows, n_total, len(race_horses), len(ok_ids))
    if a.json:
        open(a.json, "w", encoding="utf-8").write(json.dumps(rows, ensure_ascii=False, default=str))
