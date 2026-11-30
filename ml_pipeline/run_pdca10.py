#!/usr/bin/env python3
"""PDCA#10: 条件絞り込み仮説の一括検証(予測キャッシュ利用、再学習なし)。

事前固定した仮説(結果を見る前に確定。追加・削除しない):
  セグメント(レース単位属性。すべて発走前に既知=リークなし): 芝/ダート、距離4区分、
    クラス4区分(重賞/OP・3勝/1・2勝/未勝利・新馬)、頭数(多頭数>=16/少頭数<=12)
  オッズ乖離: 全レースに対し model_prob/market_prob >= {1.2,1.5} × 最低オッズ {なし,3,5}
  券種: データが単勝オッズ・単勝払戻のみのため検証不能(PDCA#11課題)。
選定: shrinkage・EV閾値・オッズ上限は run_pdca4.evaluate_cached_model が各窓のValid(窓k以前)のみで
  決定しTestへ固定適用(Test結果での選定なし)。セグメント/フィルタ自体は選ばず、全仮説を報告する。
採用判定: evaluate_pdca_adoption(無変更)。ベースライン=同一レース群の1番人気単勝。
多重比較: 仮説数kを明記し、採用候補は多重比較で割り引いて解釈する(PDCA_LOG参照)。
使い方: python3 run_pdca10.py [--features pdca9]
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from run_pdca4 import (  # noqa: E402
    MAX_ODDS_CANDIDATES, favorite_baseline_bets, load_or_build_cache, pooled_to_ev_rows,
    evaluate_cached_model, LABEL_TO_KEY,
)
import run_pdca4  # noqa: E402  (評価ラベルEVAL_LABEL_KEYの切替用)
from fetch_historical_results import RACE_CACHE_PATH, load_json_cache  # noqa: E402
from ev_sharpe_simulator import evaluate_pdca_adoption  # noqa: E402
from compute_backtest_stats import calibration_bins, calibration_error, roi, roi_excluding_max_payout, sharpe_ratio  # noqa: E402

MIN_BETS_SEGMENT = 30   # 事前固定: Valid側選定の最小賭け数(セグメント)
MIN_BETS_ALL = 100      # 事前固定: 全レース版と同じ


def _dist_band(d):
    if d is None:
        return None
    return "短距離<=1400" if d <= 1400 else "マイル1401-1800" if d <= 1800 else "中距離1801-2200" if d <= 2200 else "長距離>=2201"


def _class_band(meta):
    if meta.get("grade") in ("G1", "G2", "G3"):
        return "重賞"
    c = meta.get("class_level")
    return {"オープン": "OP・3勝", "3勝クラス": "OP・3勝", "2勝クラス": "1・2勝", "1勝クラス": "1・2勝",
            "未勝利": "未勝利・新馬", "新馬": "未勝利・新馬"}.get(c)


def build_segments(meta_by_race: dict) -> dict:
    """仮説名 -> race_id述語。属性が欠損のレースはどのセグメントにも入らない(推測で埋めない)。"""
    def m(rid):
        return meta_by_race.get(rid, {})
    segs = {
        "芝": lambda r: m(r).get("surface") == "turf",
        "ダート": lambda r: m(r).get("surface") == "dirt",
        "多頭数>=16": lambda r: (m(r).get("head_count") or 0) >= 16,
        "少頭数<=12": lambda r: 0 < (m(r).get("head_count") or 0) <= 12,
    }
    for b in ("短距離<=1400", "マイル1401-1800", "中距離1801-2200", "長距離>=2201"):
        segs[b] = (lambda b: lambda r: _dist_band(m(r).get("distance_m")) == b)(b)
    for c in ("重賞", "OP・3勝", "1・2勝", "未勝利・新馬"):
        segs[f"クラス:{c}"] = (lambda c: lambda r: _class_band(m(r)) == c)(c)
    return segs


def odds_filters() -> dict:
    out = {}
    for ratio in (1.2, 1.5):
        for mo in (None, 3.0, 5.0):
            name = f"乖離>={ratio}" + (f"&odds>={mo:g}" if mo else "")
            out[name] = (lambda ratio, mo: lambda r: r["market_prob"] > 0 and r["model_prob"] / r["market_prob"] >= ratio
                         and (mo is None or r["odds"] >= mo))(ratio, mo)
    return out


def _verdict_row(hyp, model, res, base_bets):
    bets = res["bets"]
    row = {"hyp": hyp, "model": model, "n_bets": len(bets), "n_base": len(base_bets)}
    if len(bets) < 2 or len(base_bets) < 2:
        return {**row, "adopt": False, "note": "賭け数不足"}
    b_sr = sharpe_ratio(base_bets)
    base = {"roi": roi(base_bets), "roi_excluding_max_payout": roi_excluding_max_payout(base_bets),
            "sharpe": b_sr["sharpe"], "std_return": b_sr["std_return"], "n_bets": len(base_bets)}
    sr = sharpe_ratio(bets)
    cal = calibration_error(calibration_bins(res["cal_input"], n_bins=5)) if res["cal_input"] else None
    cand = {"roi": roi(bets), "roi_excluding_max_payout": roi_excluding_max_payout(bets), "sharpe": sr["sharpe"],
            "std_return": sr["std_return"], "n_bets": len(bets), "calibration_error": cal}
    v = evaluate_pdca_adoption(cand, base, bets, base_bets, min_test_races=20)
    ci = v["confidence_interval"]
    return {**row, "hit": sum(b["payout"] > 0 for b in bets) / len(bets), "roi": cand["roi"], "base_roi": base["roi"],
            "std_ratio": (sr["std_return"] / base["std_return"]) if sr["std_return"] and base["std_return"] else None,
            "ci_low": ci.get("ci_low"), "ci_high": ci.get("ci_high"), "sharpe": sr["sharpe"],
            "adopt": v["adopt"], "reasons": v["reasons"]}


def run(features: str, label: str = "win", hist: str = "mod") -> list[dict]:
    cache = load_or_build_cache(features, refresh=False, label=label, hist=hist)
    scope = cache["scopes"]["全レース版"]
    meta = {rid: {k: v.get(k) for k in ("grade", "class_level", "surface", "distance_m", "head_count")}
            for rid, v in load_json_cache(RACE_CACHE_PATH).items()}
    segs, filts = build_segments(meta), odds_filters()
    rows = []
    for model, wp in scope["models"].items():
        for name, pred in segs.items():
            wins = [{"valid": [r for r in w["valid"] if pred(r["race_id"])],
                     "test": [r for r in w["test"] if pred(r["race_id"])]} for w in wp]
            test_ev = pooled_to_ev_rows([r for w in wins for r in w["test"]])
            base_bets = favorite_baseline_bets(test_ev) if test_ev else []
            res = evaluate_cached_model(wins, MAX_ODDS_CANDIDATES, MIN_BETS_SEGMENT)
            rows.append(_verdict_row(f"セグメント:{name}", model, res, base_bets))
        wins_all = [{"valid": w["valid"], "test": w["test"]} for w in wp]
        base_all = favorite_baseline_bets(pooled_to_ev_rows([r for w in wins_all for r in w["test"]]))
        for name, f in filts.items():
            res = evaluate_cached_model(wins_all, MAX_ODDS_CANDIDATES, MIN_BETS_ALL, ev_filter=f)
            rows.append(_verdict_row(f"オッズ乖離:{name}", model, res, base_all))
        print(f"[{model}] 完了", flush=True)
    return rows


def print_table(rows: list[dict]) -> None:
    f = lambda x, p=False, nd=3: "N/A" if x is None else (f"{x:.1%}" if p else f"{x:.{nd}f}")  # noqa: E731
    print(f"\n### PDCA#10 結果(仮説数k={len({r['hyp'] for r in rows})}、モデル3、計{len(rows)}検定)")
    print("| 仮説 | モデル | n_bets | 的中率 | ROI | 基準ROI(1番人気) | STD比 | 95%CI | シャープ | 採用 |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        if "note" in r:
            print(f"| {r['hyp']} | {r['model']} | {r['n_bets']} | - | - | - | - | - | - | False({r['note']}) |")
            continue
        ci = "-" if r["ci_low"] is None else f"[{r['ci_low']:+.1%}, {r['ci_high']:+.1%}]"
        print(f"| {r['hyp']} | {r['model']} | {r['n_bets']} | {f(r['hit'], True)} | {f(r['roi'], True)} | {f(r['base_roi'], True)} | "
              f"{f(r['std_ratio'], nd=1)}x | {ci} | {f(r['sharpe'], nd=4)} | {r['adopt']} |")
    n_adopt = sum(1 for r in rows if r.get("adopt"))
    n_roi100 = sum(1 for r in rows if (r.get("roi") or 0) > 1.0 and r["n_bets"] >= 30)
    print(f"\n採用True: {n_adopt}/{len(rows)}、ROI>100%(n>=30): {n_roi100}/{len(rows)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", default="pdca9")
    ap.add_argument("--json", help="結果をJSONで保存するパス(任意)")
    ap.add_argument("--selftest", action="store_true", help="セグメント定義・フィルタの自己テスト(キャッシュ不要)")
    ap.add_argument("--label", choices=sorted(LABEL_TO_KEY), default="win", help="使う予測キャッシュの学習ラベル(win=真の1着/mod=旧)")
    ap.add_argument("--hist-label", choices=sorted(LABEL_TO_KEY), default="win", help="使う予測キャッシュの履歴特徴量ラベル(win=真の1着/mod=#12まで)")
    ap.add_argument("--eval-label", choices=sorted(LABEL_TO_KEY), default="win", help="評価の勝ちラベル(win=真の1着/mod=旧)")
    a = ap.parse_args()
    run_pdca4.EVAL_LABEL_KEY = LABEL_TO_KEY[a.eval_label]
    if a.selftest:
        meta = {"a": {"grade": "G1", "class_level": None, "surface": "turf", "distance_m": 1600, "head_count": 16},
                "b": {"grade": None, "class_level": "未勝利", "surface": "dirt", "distance_m": 1200, "head_count": 10},
                "c": {"grade": None, "class_level": None, "surface": None, "distance_m": None, "head_count": None}}
        sg = build_segments(meta)
        assert sg["芝"]("a") and not sg["ダート"]("a") and sg["ダート"]("b")
        assert sg["マイル1401-1800"]("a") and sg["短距離<=1400"]("b")
        assert sg["クラス:重賞"]("a") and sg["クラス:未勝利・新馬"]("b")
        assert sg["多頭数>=16"]("a") and sg["少頭数<=12"]("b")
        assert not any(f("c") for f in sg.values()), "属性欠損レースはどのセグメントにも入らない(推測で埋めない)"
        assert not any(f("zz") for f in sg.values()), "未知のrace_idも同様"
        of = odds_filters()
        assert len(of) == 6
        row = {"market_prob": 0.1, "model_prob": 0.13, "odds": 9.0}
        assert of["乖離>=1.2"](row) and not of["乖離>=1.5"](row) and of["乖離>=1.2&odds>=5"](row)
        assert not of["乖離>=1.2&odds>=5"]({**row, "odds": 4.0})
        print("run_pdca10.py 自己テストOK")
        sys.exit(0)
    out = run(a.features, a.label, a.hist_label)
    print_table(out)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, default=str))
