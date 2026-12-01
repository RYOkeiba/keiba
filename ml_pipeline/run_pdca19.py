#!/usr/bin/env python3
"""PDCA#19: オッズ完全除外モデル(純粋実力モデル)による、市場に対する乖離領域のエッジ探索。事前登録は PDCA_LOG.md「PDCA#19 事前登録」。

- 純粋モデル: 市場オフセットなしのレース内softmax線形(`race_model.train_race_model`)、特徴量=DEFAULT_FEATURE_COLUMNS(24)+#16属性4=28、オッズ・人気は一切使わない。
  学習期間の直近20%で temperature scaling(Testは較正に使わない)。
- 市場の暗黙確率 q は評価の物差しと精算にのみ使用。乖離比 r=p_cal/q。ゾーンH: r>=1.5、L: r<=2/3(固定)。全頭に単勝100円。
- 主指標: P1=ゾーンHの勝率−平均q、P2=ゾーンHのROI−全馬ROI(レース単位クラスタ・ブートストラップ、B=2000、種20261201、95%CI下限>0)、
  P3=払戻上位1%除外ROI差の点推定>0。P1〜P3の全てを満たす場合のみ「市場エッジの兆候あり」。
使い方: python3 run_pdca19.py [--json out.json] / --selftest
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

HALF_LIFE = 365.0
B_BOOT = 2000
SEED = 20261201
R_HIGH, R_LOW = 1.5, 2.0 / 3.0
BIN_EDGES = [0.5, 0.8, 1.25, 2.0]
BIN_LABELS = ["r<0.5", "0.5≤r<0.8", "0.8≤r<1.25", "1.25≤r<2", "r≥2"]
FORBIDDEN_COLS = {"odds", "popularity"}


def zone_of(r: float) -> str:
    return "H" if r >= R_HIGH else "L" if r <= R_LOW + 1e-12 else "M"


def bin_of(r: float) -> int:
    return sum(r >= e for e in BIN_EDGES)


def roi_excluding_top(payouts: list[float], pct: float = 0.01) -> float | None:
    """賭け(払戻=0か100×オッズ)のうち払戻の大きい順にceil(pct×N)件を除いたROI(各100円)。"""
    n = len(payouts)
    if n == 0:
        return None
    k = max(1, math.ceil(n * pct))
    kept = sorted(payouts, reverse=True)[k:]
    return sum(kept) / (100.0 * len(kept)) if kept else None


def race_stats(horses_by_race: dict[str, list[dict]], zone: str) -> dict[str, np.ndarray]:
    """レースごとのゾーン内集計(頭数・的中数・q合計・払戻合計)と全馬の頭数・払戻合計。horses: [{'r','q','odds','won'}]。"""
    ids = sorted(horses_by_race)
    cols = {k: np.zeros(len(ids)) for k in ("n_z", "w_z", "q_z", "pay_z", "n_a", "pay_a")}
    for i, rid in enumerate(ids):
        for h in horses_by_race[rid]:
            pay = 100.0 * h["odds"] if h["won"] else 0.0
            cols["n_a"][i] += 1
            cols["pay_a"][i] += pay
            if zone_of(h["r"]) == zone:
                cols["n_z"][i] += 1
                cols["w_z"][i] += 1.0 if h["won"] else 0.0
                cols["q_z"][i] += h["q"]
                cols["pay_z"][i] += pay
    return cols


def stat_values(c: dict[str, np.ndarray], w: np.ndarray | None = None) -> dict[str, float]:
    """重みw(ブートストラップの復元抽出回数。Noneは全て1)での P1(勝率−平均q)・ROI_zone・ROI_all・P2(差)。"""
    w = np.ones(len(c["n_z"])) if w is None else w
    nz, na = float((w * c["n_z"]).sum()), float((w * c["n_a"]).sum())
    wz, qz = float((w * c["w_z"]).sum()), float((w * c["q_z"]).sum())
    roi_z = float((w * c["pay_z"]).sum()) / (100.0 * nz) if nz > 0 else float("nan")
    roi_a = float((w * c["pay_a"]).sum()) / (100.0 * na) if na > 0 else float("nan")
    return {"n_z": nz, "win_rate": wz / nz if nz > 0 else float("nan"), "mean_q": qz / nz if nz > 0 else float("nan"),
            "P1": (wz - qz) / nz if nz > 0 else float("nan"), "roi_zone": roi_z, "roi_all": roi_a, "P2": roi_z - roi_a}


def cluster_bootstrap(c: dict[str, np.ndarray], B: int = B_BOOT, seed: int = SEED) -> dict[str, tuple[float, float]]:
    """レース単位のクラスタ・ブートストラップ(レースを復元抽出)でP1・P2の95%CI(2.5%/97.5%点)。"""
    rng = np.random.default_rng(seed)
    n = len(c["n_z"])
    p1, p2 = np.empty(B), np.empty(B)
    for b in range(B):
        w = rng.multinomial(n, np.full(n, 1.0 / n)).astype(float)
        s = stat_values(c, w)
        p1[b], p2[b] = s["P1"], s["P2"]
    ok1, ok2 = ~np.isnan(p1), ~np.isnan(p2)
    q = lambda a, ok: (float(np.percentile(a[ok], 2.5)), float(np.percentile(a[ok], 97.5)))  # noqa: E731
    return {"P1": q(p1, ok1), "P2": q(p2, ok2)}


def paired_ci(diffs: list[float]) -> tuple[float, float, float]:
    n = len(diffs)
    m = sum(diffs) / n
    se = math.sqrt(sum((d - m) ** 2 for d in diffs) / (n - 1) / n)
    return m, m - 1.96 * se, m + 1.96 * se


def trimmed_diff(horses_by_race: dict, zone: str) -> dict:
    """P3: 払戻上位1%除外ROIの差(ゾーン−全馬)。"""
    zone_pay, all_pay = [], []
    for hs in horses_by_race.values():
        for h in hs:
            pay = 100.0 * h["odds"] if h["won"] else 0.0
            all_pay.append(pay)
            if zone_of(h["r"]) == zone:
                zone_pay.append(pay)
    rz, ra_ = roi_excluding_top(zone_pay), roi_excluding_top(all_pay)
    return {"roi_ex_zone": rz, "roi_ex_all": ra_, "P3": None if rz is None or ra_ is None else rz - ra_}


def analyze(horses_by_race: dict[str, list[dict]], zone: str, B: int = B_BOOT) -> dict:
    c = race_stats(horses_by_race, zone)
    s = stat_values(c)
    ci = cluster_bootstrap(c, B)
    t = trimmed_diff(horses_by_race, zone)
    return {**s, "P1_ci": ci["P1"], "P2_ci": ci["P2"], **t}


def selftest() -> None:
    assert zone_of(1.5) == "H" and zone_of(1.4999) == "M" and zone_of(2 / 3) == "L" and zone_of(0.67) == "M" and zone_of(0.3) == "L"
    assert [bin_of(x) for x in (0.4, 0.5, 0.79, 0.8, 1.24, 1.25, 1.99, 2.0, 5.0)] == [0, 1, 1, 2, 2, 3, 3, 4, 4]
    # 外れ値除外ROI: 100件(うち1件が払戻10000円、1件が200円)→上位ceil(1%×100)=1件(10000円)を除く
    pays = [0.0] * 98 + [10000.0, 200.0]
    assert abs(roi_excluding_top(pays) - 200.0 / (100.0 * 99)) < 1e-12
    assert roi_excluding_top([]) is None and roi_excluding_top([500.0]) is None, "1件だけなら除外すると空"
    # 集計: ゾーンH 3頭(勝ち1頭、odds 10)、全馬6頭
    hbr = {"R1": [{"r": 2.0, "q": 0.1, "odds": 10.0, "won": True}, {"r": 1.0, "q": 0.5, "odds": 2.0, "won": False}, {"r": 0.5, "q": 0.4, "odds": 2.5, "won": False}],
           "R2": [{"r": 1.6, "q": 0.2, "odds": 5.0, "won": False}, {"r": 1.0, "q": 0.5, "odds": 2.0, "won": True}, {"r": 0.9, "q": 0.3, "odds": 3.3, "won": False}]}
    c = race_stats(hbr, "H")
    s = stat_values(c)
    assert s["n_z"] == 2 and abs(s["win_rate"] - 0.5) < 1e-12 and abs(s["mean_q"] - 0.15) < 1e-12 and abs(s["P1"] - 0.35) < 1e-12
    assert abs(s["roi_zone"] - 1000.0 / 200.0) < 1e-12 and abs(s["roi_all"] - 1200.0 / 600.0) < 1e-12 and abs(s["P2"] - 3.0) < 1e-12
    # ブートストラップ: 再現可能(同じ種→同じCI)で、CIは点推定を含み、重みが全て1のとき統計量は一致
    rng = np.random.default_rng(1)
    big = {}
    for i in range(300):  # ゾーンHの馬は勝率が市場qより明確に高い設計(真の勝率=q+0.1)
        hs = []
        for j in range(6):
            q = 0.05 + 0.03 * j
            hs.append({"r": 2.0 if j == 0 else 1.0, "q": q if j else 0.1, "odds": 0.9 / (q if j else 0.1), "won": bool(rng.random() < ((q + 0.1) if j == 0 else q))})
        big[f"R{i}"] = hs
    a1, a2 = analyze(big, "H", B=300), analyze(big, "H", B=300)
    assert a1 == a2, "同じ種なら同じ結果(再現可能)"
    assert a1["P1_ci"][0] < a1["P1"] < a1["P1_ci"][1] and a1["P1_ci"][0] > 0, "設計どおり勝率>qが検出される(CI下限>0)"
    # 帰無: 勝率=q なら下限は0以下
    null = {}
    for i in range(300):
        null[f"R{i}"] = [{"r": 2.0 if j == 0 else 1.0, "q": 0.1 + 0.03 * j, "odds": 0.9 / (0.1 + 0.03 * j), "won": bool(rng.random() < 0.1 + 0.03 * j)} for j in range(6)]
    an = analyze(null, "H", B=300)
    assert an["P1_ci"][0] <= 0 <= an["P1_ci"][1] or an["P1_ci"][0] <= 0.02, "帰無(勝率=q)ではCIが0付近"
    m, lo, hi = paired_ci([-.1, -.2, -.15, -.12]); assert hi < 0 and lo < m < hi
    # 純粋モデルのオッズ不使用: 特徴量リストにodds/popularityが無い
    from race_model import DEFAULT_FEATURE_COLUMNS
    from pdca_att import ATT_COLS
    assert not (FORBIDDEN_COLS & set(DEFAULT_FEATURE_COLUMNS + ATT_COLS)), "特徴量にオッズ・人気を含めてはならない"
    assert len(DEFAULT_FEATURE_COLUMNS + ATT_COLS) == 28
    print("run_pdca19.py 自己テストOK(ゾーン・区分・外れ値除外・集計式・クラスタブートストラップ(再現性・検出力・帰無)・特徴量にオッズ/人気なし)")


def pure_fit_predict(train_matrix, test_matrix, cols, half_life):
    """市場オフセットなしの純粋モデル。学習期間の直近20%で較正(temperature scaling)、Testへ適用してレース内再正規化。"""
    from lgb_model import _split_calibration_tail
    from race_model import (apply_temperature_scaling, fit_temperature_scaling, predict_proba, renormalize_within_race,
                            train_race_model, vectorize)
    from time_series_split import recency_weights
    assert not (FORBIDDEN_COLS & set(cols)), "特徴量にオッズ・人気を含めてはならない"
    fit_rows, calib_rows = _split_calibration_tail(train_matrix)
    X, y, ids, stats = vectorize(fit_rows, cols)
    dates = [r["race_date"] for r in fit_rows]
    sw = np.array(recency_weights(dates, max(dates), half_life)) if half_life else None
    w = train_race_model(X, y, ids, sample_weights=sw)
    Xt, _, idt, _ = vectorize(test_matrix, cols, fit_stats=stats)
    p = predict_proba(Xt, idt, w)
    if calib_rows:
        Xc, yc, idc, _ = vectorize(calib_rows, cols, fit_stats=stats)
        a, b = fit_temperature_scaling(predict_proba(Xc, idc, w), yc)
        p = renormalize_within_race(apply_temperature_scaling(p, a, b), idt)
    return p


def run() -> dict:
    import build_features
    import race_model
    import run_pdca4
    from fetch_historical_results import RACE_CACHE_PATH, cache_to_feature_rows, load_json_cache
    from compute_backtest_stats import calibration_bins, calibration_error
    from probability_model import market_implied_probabilities
    from pdca_att import ATT_COLS, att_row, make_att_fn
    assert race_model.LABEL_KEY == "target" and build_features.HISTORY_WIN_LABEL == "target", "学習・履歴とも真の1着で実行する"
    races = load_json_cache(RACE_CACHE_PATH)
    att_of = make_att_fn(races)
    windows = run_pdca4.build_windows_once(cache_to_feature_rows(races), cache_to_feature_rows(races))
    cols = list(race_model.DEFAULT_FEATURE_COLUMNS) + ATT_COLS
    rows = []
    invariance = None
    for wi, w in enumerate(windows):
        tr = [att_row(r, att_of(r)) for r in w["train_matrix"]]
        te = [att_row(r, att_of(r)) for r in w["test_matrix"]]
        p = pure_fit_predict(tr, te, cols, HALF_LIFE)
        if wi == 0:  # オッズ・人気の不変性テスト: 全行のオッズ・人気を定数に置き換えても予測が完全に同一
            tr2 = [{**r, "odds": 1.0, "popularity": 1} for r in tr]
            te2 = [{**r, "odds": 1.0, "popularity": 1} for r in te]
            invariance = float(np.max(np.abs(pure_fit_predict(tr2, te2, cols, HALF_LIFE) - p)))
        for r, pi in zip(te, p):
            rows.append({"race_id": r["race_id"], "win": r["target"] == 1, "odds": r.get("odds"), "p": float(pi), "window": wi})
        print(f"[窓 {w['train_end']}] 純粋モデル 学習・較正・予測完了", flush=True)
    by_race = defaultdict(list)
    for r in rows:
        by_race[r["race_id"]].append(r)
    horses_by_race, n_excl, win_by_window = {}, 0, defaultdict(lambda: defaultdict(list))
    nll_pure, nll_mkt, cal_in = [], [], []
    for rid, hs in by_race.items():
        if any(not h["odds"] for h in hs):
            n_excl += 1
            continue
        q = market_implied_probabilities({str(i): h["odds"] for i, h in enumerate(hs)})
        tot = sum(h["p"] for h in hs)
        lst = []
        for i, h in enumerate(hs):
            pn, qi = h["p"] / tot, q[str(i)]
            lst.append({"r": pn / qi, "q": qi, "odds": h["odds"], "won": h["win"], "window": h["window"], "p": pn})
            cal_in.append({"predicted_prob": pn, "won": h["win"]})
        horses_by_race[rid] = lst
        winners = [x for x in lst if x["won"]]
        if len(winners) == 1:
            nll_pure.append(-math.log(max(winners[0]["p"], 1e-300)))
            nll_mkt.append(-math.log(max(winners[0]["q"], 1e-300)))
    out = {"n_races": len(horses_by_race), "n_excluded_missing_odds": n_excl, "invariance_max_abs_diff": invariance}
    out["primary_H"] = analyze(horses_by_race, "H")
    out["secondary_L"] = analyze(horses_by_race, "L")
    ph = out["primary_H"]
    out["P1_ok"] = ph["P1_ci"][0] > 0
    out["P2_ok"] = ph["P2_ci"][0] > 0
    out["P3_ok"] = ph["P3"] is not None and ph["P3"] > 0
    out["edge_signal"] = bool(out["P1_ok"] and out["P2_ok"] and out["P3_ok"])
    # S2: 5区分の較正表
    table = []
    for k in range(5):
        hs = [h for lst in horses_by_race.values() for h in lst if bin_of(h["r"]) == k]
        if not hs:
            table.append({"bin": BIN_LABELS[k], "n": 0})
            continue
        pays = [100.0 * h["odds"] if h["won"] else 0.0 for h in hs]
        table.append({"bin": BIN_LABELS[k], "n": len(hs), "mean_p": sum(h["p"] for h in hs) / len(hs), "mean_q": sum(h["q"] for h in hs) / len(hs),
                      "win_rate": sum(h["won"] for h in hs) / len(hs), "roi": sum(pays) / (100.0 * len(hs)), "roi_ex1": roi_excluding_top(pays)})
    out["S2_bins"] = table
    out["S3"] = {"nll_pure": sum(nll_pure) / len(nll_pure), "nll_market": sum(nll_mkt) / len(nll_mkt), "diff_pure_minus_market": paired_ci([a - b for a, b in zip(nll_pure, nll_mkt)]),
                 "calibration_error": calibration_error(calibration_bins(cal_in, n_bins=5)), "n_nll_races": len(nll_pure)}
    # S4: 窓ごとの安定性(ゾーンH)
    stab = []
    for wi in range(len(windows)):
        sub = {rid: [h for h in lst if h["window"] == wi] for rid, lst in horses_by_race.items()}
        sub = {k: v for k, v in sub.items() if v}
        s = stat_values(race_stats(sub, "H"))
        stab.append({"window": wi, "n_H": s["n_z"], "P1": s["P1"], "P2": s["P2"]})
    out["S4_windows"] = stab
    return out


def print_report(o: dict) -> None:
    print(f"\n不変性テスト(オッズ・人気を定数化しても予測が同一): 最大絶対差={o['invariance_max_abs_diff']} → {'合格' if o['invariance_max_abs_diff'] == 0 else '不合格(結論を保留)'}")
    print(f"対象: 全頭にオッズがあるTestレース {o['n_races']}(欠損で除外 {o['n_excluded_missing_odds']})")
    for name, key in (("**主** ゾーンH(r≥1.5)", "primary_H"), ("副 ゾーンL(r≤2/3)", "secondary_L")):
        a = o[key]
        print(f"\n### {name}: {a['n_z']:.0f}頭")
        print(f"- P1 勝率−平均q: 勝率{a['win_rate']:.4f} − q{a['mean_q']:.4f} = {a['P1']:+.4f} [{a['P1_ci'][0]:+.4f}, {a['P1_ci'][1]:+.4f}]")
        print(f"- P2 ROI−全馬ROI: {a['roi_zone']:.3f} − {a['roi_all']:.3f} = {a['P2']:+.3f} [{a['P2_ci'][0]:+.3f}, {a['P2_ci'][1]:+.3f}]")
        print(f"- P3 払戻上位1%除外ROI差: {a['roi_ex_zone']:.3f} − {a['roi_ex_all']:.3f} = {a['P3']:+.3f}")
    print(f"\n判定(主ゾーンH): P1={'○' if o['P1_ok'] else '×'}(下限>0) P2={'○' if o['P2_ok'] else '×'}(下限>0) P3={'○' if o['P3_ok'] else '×'}(点推定>0) → **{'市場エッジの兆候あり' if o['edge_signal'] else '検出されず'}**")
    print("\n### S2 乖離比5区分の較正表\n| 区分 | 頭数 | 平均p_cal | 平均q | 勝率 | ROI | 外れ値除外ROI |\n|---|---|---|---|---|---|---|")
    for t in o["S2_bins"]:
        print(f"| {t['bin']} | {t['n']} | " + (" | ".join([f"{t['mean_p']:.4f}", f"{t['mean_q']:.4f}", f"{t['win_rate']:.4f}", f"{t['roi']:.3f}", f"{t['roi_ex1']:.3f}"]) if t["n"] else "- | - | - | - | -") + " |")
    s3 = o["S3"]
    print(f"\nS3 勝ち馬の対数損失({s3['n_nll_races']}レース): 純粋 {s3['nll_pure']:.4f} / 市場 {s3['nll_market']:.4f}、差(純粋−市場) {s3['diff_pure_minus_market'][0]:+.4f} [{s3['diff_pure_minus_market'][1]:+.4f}, {s3['diff_pure_minus_market'][2]:+.4f}]、p_cal較正誤差 {s3['calibration_error']:.4f}")
    print("S4 窓ごとのゾーンH: " + " / ".join(f"窓{w['window']}: n={w['n_H']:.0f} P1={w['P1']:+.3f} P2={w['P2']:+.2f}" for w in o["S4_windows"]))
    print(f"S4 正の窓数: P1 {sum(1 for w in o['S4_windows'] if w['P1'] > 0)}/{len(o['S4_windows'])}、P2 {sum(1 for w in o['S4_windows'] if w['P2'] > 0)}/{len(o['S4_windows'])}")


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
