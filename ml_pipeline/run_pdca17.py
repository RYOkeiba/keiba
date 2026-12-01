#!/usr/bin/env python3
"""PDCA#17: 着順役割別マルチヘッド予測(head1=P(1st)、head2=2着粘りスコア→P(2nd | 1st=i))の評価。事前登録は PDCA_LOG.md「PDCA#17 事前登録」。

- head1: 既存の①市場オフセット残差線形(真の1着ラベル、履歴勝率も真の1着=系統D)。head2: 同一の構造・特徴量・ハイパーパラメータで、
  **各訓練レースから1着馬を除いた馬群を、2着(finish==2)ラベルで学習**。市場オフセットは残った馬の市場確率を再正規化したlogit。
- 推論: head2を全頭にsoftmaxして s_j、P2(j|i)=s_j/(1−s_i)。比較: Harville(head1のみ) p_j/(1−p_i)、市場 q_j/(1−q_i)。
- 主指標M1: 条件付き2着の対数損失 −log P(j*|i*)。head2対Harvilleの差のレース単位平均と95%CI。判定: CI上限<0 → 改善あり。
- 参考M2: 馬連の上位1点(同時確率最大)のROI(払戻は`payouts.json`)。整合性: head1がD①(preds_pdca9_win_hwin.json)と一致(≤1e-9)。
- 学習は窓内の過去のみ。テスト行の着順は予測に使わない(観測値i*,j*は対数尤度の計算にのみ使用)。
使い方: python3 run_pdca17.py [--json out.json] / --selftest
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from race_model import (DEFAULT_FEATURE_COLUMNS, market_prob_offset, predict_proba_with_offset,  # noqa: E402
                        train_race_model_with_offset, vectorize)
from time_series_split import recency_weights  # noqa: E402
from probability_model import market_implied_probabilities  # noqa: E402

HALF_LIFE = 365.0


# ── head2の訓練データ(1着馬を除き、2着をラベルに) ─────────────────────────
def build_head2_train(train_matrix: list[dict], finish_by: dict) -> list[dict]:
    """各レースから1着馬(finish==1)を除き、ラベル target2=(finish==2)。2着ラベルの無いレースは除外。着順は過去レースの確定結果。"""
    rows = []
    for r in train_matrix:
        fin = finish_by.get((r["race_id"], r["horse_id"]))
        if fin == 1:
            continue
        rows.append({**r, "target2": 1 if fin == 2 else 0})
    has2 = {r["race_id"] for r in rows if r["target2"]}
    return [r for r in rows if r["race_id"] in has2]


def head2_fit_predict(train_matrix, test_matrix, feature_cols, half_life, finish_by) -> np.ndarray:
    rows = build_head2_train(train_matrix, finish_by)
    X, y, ids, stats = vectorize(rows, feature_cols, label_key="target2")
    off = market_prob_offset(rows, ids)  # 1着馬を除いた馬群の市場確率(再正規化)のlogit
    dates = [r["race_date"] for r in rows]
    sw = np.array(recency_weights(dates, max(dates), half_life)) if half_life else None
    w = train_race_model_with_offset(X, y, ids, off, sample_weights=sw)
    Xt, _, idt, _ = vectorize(test_matrix, feature_cols, fit_stats=stats)
    return predict_proba_with_offset(Xt, idt, w, market_prob_offset(test_matrix, idt))


# ── 条件付き確率と指標 ────────────────────────────────────────────────────
def cond2(prob: dict, i, j) -> float:
    """1着=iの条件で2着=jの確率 = prob_j/(1−prob_i)(probは合計1)。"""
    d = 1.0 - prob[i]
    return prob[j] / d if d > 1e-12 else 0.0


def pair_joint(p: dict, s: dict | None, a, b) -> float:
    """馬連(順不同の組{a,b})の同時確率。s=None→Harville(p のみ)、sあり→ P1(i)·s_j/(1−s_i) の和。"""
    q = s if s is not None else p
    return p[a] * cond2(q, a, b) + p[b] * cond2(q, b, a)


def best_pair(p: dict, s: dict | None) -> tuple:
    keys = sorted(p)
    best, arg = -1.0, None
    for x in range(len(keys)):
        for y in range(x + 1, len(keys)):
            v = pair_joint(p, s, keys[x], keys[y])
            if v > best + 1e-15:
                best, arg = v, (keys[x], keys[y])
    return arg


def paired_ci(diffs: list[float]) -> tuple[float, float, float]:
    n = len(diffs)
    m = sum(diffs) / n
    var = sum((d - m) ** 2 for d in diffs) / (n - 1)
    se = math.sqrt(var / n)
    return m, m - 1.96 * se, m + 1.96 * se


def race_losses(horses: list[dict]) -> dict | None:
    """horses: [{'key', 'finish', 'p1', 's2', 'odds'}]。勝ち馬・2着馬がちょうど1頭でなければNone。"""
    w = [h for h in horses if h["finish"] == 1]
    s = [h for h in horses if h["finish"] == 2]
    if len(w) != 1 or len(s) != 1:
        return None
    i, j = w[0]["key"], s[0]["key"]
    tot1, tot2 = sum(h["p1"] for h in horses), sum(h["s2"] for h in horses)
    p = {h["key"]: h["p1"] / tot1 for h in horses}
    s2 = {h["key"]: h["s2"] / tot2 for h in horses}
    out = {"harville": -math.log(max(cond2(p, i, j), 1e-300)), "head2": -math.log(max(cond2(s2, i, j), 1e-300))}
    if all(h["odds"] for h in horses):
        q = market_implied_probabilities({str(h["key"]): h["odds"] for h in horses})
        qd = {h["key"]: q[str(h["key"])] for h in horses}
        out["market"] = -math.log(max(cond2(qd, i, j), 1e-300))
    return out


def selftest() -> None:
    # 条件付き確率: p={a:.5,b:.3,c:.2}、1着a → b=.3/.5=.6, c=.4(合計1)
    p = {"a": .5, "b": .3, "c": .2}
    assert abs(cond2(p, "a", "b") - 0.6) < 1e-12 and abs(cond2(p, "a", "b") + cond2(p, "a", "c") - 1.0) < 1e-12
    # 同時確率(Harville): P{a,b} = .5*.3/.5 + .3*.5/.7、全組の合計=1
    assert abs(pair_joint(p, None, "a", "b") - (0.5 * 0.6 + 0.3 * (0.5 / 0.7))) < 1e-12
    assert abs(sum(pair_joint(p, None, x, y) for x, y in (("a", "b"), ("a", "c"), ("b", "c"))) - 1.0) < 1e-12
    assert best_pair(p, None) == ("a", "b")
    # head2が別の2着評価を持つと選ばれる組が変わる: head2は c を2着に強く推す
    s = {"a": .2, "b": .1, "c": .7}
    assert best_pair(p, s) == ("a", "c"), best_pair(p, s)
    # head2の訓練データ: 1着馬を除き2着をラベルに、2着ラベル無しのレースは除外
    tm = [{"race_id": "R1", "horse_id": h, "race_date": "2024-01-01"} for h in "abc"] + [{"race_id": "R2", "horse_id": h, "race_date": "2024-01-02"} for h in "ab"] \
        + [{"race_id": "R3", "horse_id": h, "race_date": "2024-01-03"} for h in "ab"]
    fin = {("R1", "a"): 1, ("R1", "b"): 2, ("R1", "c"): 3, ("R2", "a"): 1, ("R2", "b"): None, ("R3", "a"): 2, ("R3", "b"): 1}
    rows = build_head2_train(tm, fin)
    assert [(r["race_id"], r["horse_id"], r["target2"]) for r in rows] == [("R1", "b", 1), ("R1", "c", 0), ("R3", "a", 1)], rows
    assert all(fin[(r["race_id"], r["horse_id"])] != 1 for r in rows), "1着馬は学習に含めない"
    # 対数損失: 勝ち馬a・2着b。head2が2着bに高い確率を置けばNLLが小さい。同着(1着2頭)はNone
    hs = [{"key": "a", "finish": 1, "p1": .5, "s2": .1, "odds": 2.0}, {"key": "b", "finish": 2, "p1": .3, "s2": .6, "odds": 3.3},
          {"key": "c", "finish": 3, "p1": .2, "s2": .3, "odds": 5.0}]
    L = race_losses(hs)
    assert abs(L["harville"] + math.log(0.6)) < 1e-12 and L["head2"] < L["harville"] and "market" in L
    assert race_losses([{**hs[0]}, {**hs[1], "finish": 1}, hs[2]]) is None
    assert "market" not in race_losses([{**hs[0], "odds": None}, hs[1], hs[2]])
    m, lo, hi = paired_ci([-.1, -.2, -.15, -.12, -.18])
    assert hi < 0 and lo < m < hi
    m2, lo2, hi2 = paired_ci([.1, -.1, .2, -.2])
    assert lo2 < 0 < hi2
    # head2の学習が通る(合成データ: 2着は特徴量f大の馬)。出力はレース内で合計1
    rng = np.random.default_rng(0)
    cols = ["n_past_races"]
    tr, fb = [], {}
    for k in range(60):
        rid = f"T{k}"
        order = rng.permutation(6)
        for n in range(6):
            hid = f"h{k}_{n}"
            tr.append({"race_id": rid, "race_date": f"2024-{1 + k // 28:02d}-{1 + k % 28:02d}", "horse_id": hid, "odds": 2.0 + n,
                       "n_past_races": float(5 - order[n]), "target": 1 if order[n] == 0 else 0})
            fb[(rid, hid)] = int(order[n]) + 1
    te = [dict(r) for r in tr[:12]]
    pr = head2_fit_predict(tr, te, cols, HALF_LIFE, fb)
    assert pr.shape == (12,) and abs(pr[:6].sum() - 1) < 1e-9 and abs(pr[6:].sum() - 1) < 1e-9
    print("run_pdca17.py 自己テストOK(条件付き確率・Harville同時確率・head2訓練データ(1着除外)・対数損失・同着除外・馬連の組選択・学習の疎通)")


def run() -> dict:
    import race_model
    import build_features
    import run_pdca4
    from fetch_historical_results import RACE_CACHE_PATH, cache_to_feature_rows, load_json_cache
    from fetch_payouts import load_cache as load_pay
    from walk_forward_runner import linear_offset_fit_predict
    from compute_backtest_stats import calibration_bins, calibration_error, roi, roi_excluding_max_payout, sharpe_ratio
    from ev_sharpe_simulator import evaluate_pdca_adoption
    assert race_model.LABEL_KEY == "target" and build_features.HISTORY_WIN_LABEL == "target", "系統D(学習・履歴とも真の1着)で実行する"
    races = load_json_cache(RACE_CACHE_PATH)
    finish_by = {}
    for rid, r in races.items():
        for h in r.get("horses", []):
            f = h.get("finish_position")
            finish_by[(rid, h.get("horse_id"))] = f if isinstance(f, int) and not isinstance(f, bool) else None
    rows_all = cache_to_feature_rows(races)
    windows = run_pdca4.build_windows_once(rows_all, rows_all)
    cols = list(DEFAULT_FEATURE_COLUMNS)
    test_rows = []
    for w in windows:
        p1 = linear_offset_fit_predict(w["train_matrix"], w["test_matrix"], cols, HALF_LIFE)
        s2 = head2_fit_predict(w["train_matrix"], w["test_matrix"], cols, HALF_LIFE, finish_by)
        for r, a, b in zip(w["test_matrix"], p1, s2):
            test_rows.append({"race_id": r["race_id"], "race_date": r["race_date"], "key": r["umaban"], "horse_id": r["horse_id"], "odds": r.get("odds"),
                              "p1": float(a), "s2": float(b), "finish": finish_by.get((r["race_id"], r["horse_id"]))})
        print(f"[窓 {w['train_end']}] head1・head2 学習・予測完了", flush=True)
    # 整合性: head1がD①と一致
    cache_d = json.load(open(run_pdca4.preds_cache_path("pdca9", "win", "win"), encoding="utf-8"))
    name = next(k for k in cache_d["scopes"]["全レース版"]["models"] if k.startswith("①"))
    d_probs = [r["model_prob"] for wd in cache_d["scopes"]["全レース版"]["models"][name] for r in wd["test"]]
    mine = [r["p1"] for r in test_rows]
    integrity = {"n": len(mine), "n_ref": len(d_probs), "max_abs_diff": max(abs(a - b) for a, b in zip(mine, d_probs)) if len(mine) == len(d_probs) else None}
    integrity["ok"] = integrity["max_abs_diff"] is not None and integrity["max_abs_diff"] <= 1e-9
    by_race: dict[str, list[dict]] = {}
    for r in test_rows:
        by_race.setdefault(r["race_id"], []).append(r)
    losses = {}
    for rid, hs in by_race.items():
        L = race_losses(hs)
        if L:
            losses[rid] = L
    d_h2 = [l["head2"] - l["harville"] for l in losses.values()]
    m1 = {"n_races": len(losses), "nll_harville": sum(l["harville"] for l in losses.values()) / len(losses), "nll_head2": sum(l["head2"] for l in losses.values()) / len(losses)}
    m, lo, hi = paired_ci(d_h2)
    m1.update({"diff_head2_minus_harville": m, "ci_low": lo, "ci_high": hi, "improved": hi < 0})
    mk = [(l["head2"] - l["market"], l["harville"] - l["market"]) for l in losses.values() if "market" in l]
    m1["n_market"] = len(mk)
    m1["nll_market"] = sum(l["market"] for l in losses.values() if "market" in l) / len(mk)
    m1["head2_minus_market"] = paired_ci([a for a, _ in mk])
    m1["harville_minus_market"] = paired_ci([b for _, b in mk])
    # M2: 馬連の上位1点(払戻取得済みのレース)
    pay = load_pay()
    cand, base = [], []
    for rid, hs in by_race.items():
        pm = pay.get(rid)
        if not isinstance(pm, dict) or "error" in pm or not pm.get("umaren"):
            continue
        tot1, tot2 = sum(h["p1"] for h in hs), sum(h["s2"] for h in hs)
        p = {h["key"]: h["p1"] / tot1 for h in hs}
        s = {h["key"]: h["s2"] / tot2 for h in hs}
        for lst, sd in ((cand, s), (base, None)):
            a, b = best_pair(p, sd)
            yen = sum(e["yen"] for e in pm["umaren"] if set(e["h"]) == {a, b})
            lst.append({"race_id": rid, "stake": 100, "payout": yen})
    cal_in = [{"predicted_prob": h["p1"] / sum(x["p1"] for x in hs), "won": h["finish"] == 1} for hs in by_race.values() for h in hs]
    cal = calibration_error(calibration_bins(cal_in, n_bins=5))
    bs, cs = sharpe_ratio(base), sharpe_ratio(cand)
    b = {"roi": roi(base), "roi_excluding_max_payout": roi_excluding_max_payout(base), "sharpe": bs["sharpe"], "std_return": bs["std_return"], "n_bets": len(base)}
    c = {"roi": roi(cand), "roi_excluding_max_payout": roi_excluding_max_payout(cand), "sharpe": cs["sharpe"], "std_return": cs["std_return"], "n_bets": len(cand), "calibration_error": cal}
    v = evaluate_pdca_adoption(c, b, cand, base, min_test_races=20)
    m2 = {"n_races": len(cand), "hit_head2": sum(x["payout"] > 0 for x in cand) / len(cand), "hit_harville": sum(x["payout"] > 0 for x in base) / len(base),
          "roi_head2": c["roi"], "roi_harville": b["roi"], "roi_ex_head2": c["roi_excluding_max_payout"], "roi_ex_harville": b["roi_excluding_max_payout"],
          "ci": v["confidence_interval"], "adopt": v["adopt"], "reasons": v["reasons"], "same_pair_share": None}
    return {"integrity": integrity, "M1": m1, "M2": m2}


def print_report(out: dict) -> None:
    i, m1, m2 = out["integrity"], out["M1"], out["M2"]
    print(f"\n整合性(head1=D①): {'OK' if i['ok'] else 'NG'} (n={i['n']}/{i['n_ref']}, 最大絶対差={i['max_abs_diff']})")
    print(f"\n### M1 条件付き2着の対数損失(Test、勝ち馬・2着馬がちょうど1頭の{m1['n_races']}レース。小さいほど良い)")
    print("| 指標 | 値 |\n|---|---|")
    print(f"| Harville(head1のみ) | {m1['nll_harville']:.4f} |\n| head2(専用ヘッド) | {m1['nll_head2']:.4f} |\n| 市場(オッズ全頭あり{m1['n_market']}レース) | {m1['nll_market']:.4f} |")
    print(f"| **head2−Harville(平均、95%CI)** | **{m1['diff_head2_minus_harville']:+.5f} [{m1['ci_low']:+.5f}, {m1['ci_high']:+.5f}]** |")
    print(f"| head2−市場 | {m1['head2_minus_market'][0]:+.5f} [{m1['head2_minus_market'][1]:+.5f}, {m1['head2_minus_market'][2]:+.5f}] |")
    print(f"| Harville−市場 | {m1['harville_minus_market'][0]:+.5f} [{m1['harville_minus_market'][1]:+.5f}, {m1['harville_minus_market'][2]:+.5f}] |")
    print(f"| 判定 | {'改善あり(H1支持)' if m1['improved'] else '検出可能な改善なし(H1不支持)'} |")
    ci = m2["ci"]
    print(f"\n### M2(参考) 馬連上位1点({m2['n_races']}レース): 的中率 head2 {m2['hit_head2']:.1%} / Harville {m2['hit_harville']:.1%}、ROI head2 {m2['roi_head2']:.1%} / Harville {m2['roi_harville']:.1%}、"
          f"外れ値除外ROI {m2['roi_ex_head2']:.1%} / {m2['roi_ex_harville']:.1%}、ROI差CI[{ci.get('ci_low', float('nan')):+.1%}, {ci.get('ci_high', float('nan')):+.1%}]、ガードレール採否={m2['adopt']}")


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
