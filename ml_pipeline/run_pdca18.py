#!/usr/bin/env python3
"""PDCA#18: 2段階展開シミュレーション推論の評価。事前登録は PDCA_LOG.md「PDCA#18 事前登録」。

- 第1段階(レース単位): 出走メンバー構成・距離・馬場・当日バイアス等(発走前の情報)からペース区分(前傾/平均/後傾)を予測(多項ロジスティック)。
  学習窓内の予測は時系列ブロックのアウトオブフォールド(5分割)、評価行は学習窓全体のモデルの予測。
- 第2段階(馬単位): 既存の①市場オフセット残差線形モデル(構造・ハイパーパラメータ・学習ラベル(真の1着)は同一)。特徴量は渡し方で拡張し、
  `race_model.DEFAULT_FEATURE_COLUMNS`は変更しない。D=基準、E0=D+#16の馬の属性4つ、E1=E0+展開予測×馬の特徴の交互作用4つ。
- 主指標M1: 勝ち馬の対数損失の E1−E0(レース単位の差の平均と95%CI、CI上限<0で改善あり)。M2: E0−D。M3: 第1段階の対数損失と正解率(診断)。
- 評価行の着順・ペース・タイムは予測に使わない(対数損失の計算にのみ着順を使用)。市場オフセットは確定オッズ(既知の制約)。
使い方: python3 run_pdca18.py [--json out.json] / --selftest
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

import race_attributes as ra  # noqa: E402

HALF_LIFE = 365.0
N_FOLDS = 5
CLASSES = ["前傾(ハイ)", "平均", "後傾(スロー)"]
LAST_PACE_NUM = {"前傾(ハイ)": 1.0, "平均": 0.0, "後傾(スロー)": -1.0}
ATT_COLS = ["att_l3rank", "att_lastpace", "att_silver_gap", "att_bias_x_front"]
INT_COLS = ["x_phigh_front", "x_pslow_front", "x_phigh_kick", "x_pslow_kick"]
S1_COLS = ["n_horses", "front_share", "n_front", "distance", "is_turf", "mean_l3rank", "share_last_high", "share_last_slow", "bias_fb"]


def split_blocks(race_ids_sorted: list[str], k: int) -> list[list[str]]:
    """日付順に並べたレースIDを、連続したk個のブロックに分ける(各ブロックはほぼ同数、重なりなし)。"""
    n = len(race_ids_sorted)
    bounds = [round(i * n / k) for i in range(k + 1)]
    return [race_ids_sorted[bounds[i]:bounds[i + 1]] for i in range(k)]


def fit_stage1(X: np.ndarray, y: np.ndarray):
    """標準化(Train統計)+多項ロジスティック。欠損(NaN)はTrainの平均で補完。戻り値は予測関数。"""
    from sklearn.linear_model import LogisticRegression
    mean = np.nanmean(X, axis=0)
    mean = np.where(np.isnan(mean), 0.0, mean)
    Xf = np.where(np.isnan(X), mean, X)
    std = Xf.std(axis=0)
    std = np.where(std < 1e-9, 1.0, std)
    clf = LogisticRegression(C=1.0, max_iter=1000)
    clf.fit((Xf - mean) / std, y)
    cls = list(clf.classes_)

    def predict(Xn: np.ndarray) -> np.ndarray:
        Xn = np.where(np.isnan(Xn), mean, Xn)
        pr = clf.predict_proba((Xn - mean) / std)
        out = np.zeros((len(Xn), 3))
        for j, c in enumerate(cls):
            out[:, int(c)] = pr[:, j]
        return out
    return predict


def oof_stage1(race_ids: list[str], dates: dict, feats: dict, labels: dict, k: int = N_FOLDS, return_train_sets: bool = False):
    """学習窓内の各レースの展開予測(アウトオブフォールド)。ブロックbのレースは、他のブロックのラベルありレースだけで学習したモデルで予測する。"""
    order = sorted(race_ids, key=lambda r: (dates[r], r))
    blocks = split_blocks(order, k)
    out, used = {}, []
    for b, blk in enumerate(blocks):
        train_ids = [r for bb, other in enumerate(blocks) if bb != b for r in other if labels.get(r) is not None]
        used.append(set(train_ids))
        model = fit_stage1(np.array([feats[r] for r in train_ids], dtype=float), np.array([labels[r] for r in train_ids]))
        probs = model(np.array([feats[r] for r in blk], dtype=float))
        for r, pr in zip(blk, probs):
            out[r] = pr
    return (out, blocks, used) if return_train_sets else out


def stage2_row(row: dict, att: dict, p_high: float | None, p_slow: float | None, l3_mean: float) -> dict:
    """第2段階の特徴量(E0の4属性+E1の4交互作用)を行に付ける。欠損はNoneのまま(モデル側で欠損フラグ化)。"""
    front = att.get("front_flag")
    l3 = att.get("l3rank")
    kick = None if l3 is None else l3 - l3_mean
    bias = att.get("bias")
    r = dict(row)
    r["att_l3rank"] = l3
    r["att_lastpace"] = att.get("last_pace_num")
    r["att_silver_gap"] = att.get("silver_gap")
    r["att_bias_x_front"] = None if front is None or bias is None else bias * front
    r["x_phigh_front"] = None if front is None or p_high is None else p_high * front
    r["x_pslow_front"] = None if front is None or p_slow is None else p_slow * front
    r["x_phigh_kick"] = None if kick is None or p_high is None else p_high * kick
    r["x_pslow_kick"] = None if kick is None or p_slow is None else p_slow * kick
    return r


def paired_ci(diffs: list[float]) -> tuple[float, float, float]:
    n = len(diffs)
    m = sum(diffs) / n
    se = math.sqrt(sum((d - m) ** 2 for d in diffs) / (n - 1) / n)
    return m, m - 1.96 * se, m + 1.96 * se


def win_nll(horses: list[dict], key: str) -> float | None:
    w = [h for h in horses if h["target"] == 1]
    if len(w) != 1:
        return None
    tot = sum(h[key] for h in horses)
    p = w[0][key] / tot
    return -math.log(max(p, 1e-300))


def selftest() -> None:
    # ブロック分割: 連続・重なりなし・全レースを網羅・ほぼ同数
    ids = [f"r{i:03d}" for i in range(23)]
    bl = split_blocks(ids, 5)
    assert [r for b in bl for r in b] == ids and all(len(b) in (4, 5) for b in bl) and len(bl) == 5
    # アウトオブフォールド: ブロックbの学習に自分のブロックのレースを使わない・全レースに予測がある
    rng = np.random.default_rng(0)
    rids = [f"r{i:03d}" for i in range(100)]
    dates = {r: f"2024-{1 + i // 30:02d}-{1 + i % 30:02d}" for i, r in enumerate(rids)}
    feats = {r: list(rng.normal(size=3)) for r in rids}
    labels = {r: int(np.argmax(feats[r])) for r in rids}  # 特徴量の最大成分がクラス(学習可能)
    labels["r007"] = None
    out, blocks, used = oof_stage1(rids, dates, feats, labels, 5, return_train_sets=True)
    assert set(out) == set(rids) and all(abs(v.sum() - 1) < 1e-9 for v in out.values())
    for b, blk in enumerate(blocks):
        assert not (used[b] & set(blk)), "自分のブロックのレースで学習してはならない(アウトオブフォールド)"
        assert "r007" not in used[b], "ラベルなしのレースは学習に使わない"
    acc = np.mean([np.argmax(out[r]) == labels[r] for r in rids if labels[r] is not None])
    assert acc > 0.7, f"学習可能な構造ならアウトオブフォールドでも当たる: {acc}"
    # 第2段階の特徴量: 式と欠損の伝播
    base = {"race_id": "R", "horse_id": "H"}
    r = stage2_row(base, {"front_flag": 1, "l3rank": 5.0, "bias": -1, "last_pace_num": 1.0, "silver_gap": 0.3}, 0.5, 0.2, l3_mean=7.0)
    assert r["att_l3rank"] == 5.0 and r["att_lastpace"] == 1.0 and r["att_silver_gap"] == 0.3 and r["att_bias_x_front"] == -1
    assert r["x_phigh_front"] == 0.5 and r["x_pslow_front"] == 0.2 and abs(r["x_phigh_kick"] - 0.5 * (5.0 - 7.0)) < 1e-12 and abs(r["x_pslow_kick"] - 0.2 * (-2.0)) < 1e-12
    r2 = stage2_row(base, {"front_flag": None, "l3rank": None, "bias": 0}, 0.5, 0.2, 7.0)
    assert r2["att_bias_x_front"] is None and r2["x_phigh_front"] is None and r2["x_phigh_kick"] is None, "脚質・上がり順位が不明なら交互作用は欠損(推測で埋めない)"
    r3 = stage2_row(base, {"front_flag": 0, "l3rank": 4.0, "bias": 1}, None, None, 7.0)
    assert r3["att_bias_x_front"] == 0 and r3["x_phigh_front"] is None
    assert set(ATT_COLS + INT_COLS) <= set(r)
    # 対数損失・ペア差のCI・同着除外
    hs = [{"target": 1, "pa": .6, "pb": .3}, {"target": 0, "pa": .3, "pb": .4}, {"target": 0, "pa": .1, "pb": .3}]
    assert abs(win_nll(hs, "pa") + math.log(0.6)) < 1e-12 and abs(win_nll(hs, "pb") + math.log(0.3)) < 1e-12
    assert win_nll([{**hs[0]}, {**hs[1], "target": 1}, hs[2]], "pa") is None
    m, lo, hi = paired_ci([-.02, -.03, -.01, -.025, -.015])
    assert hi < 0 < 1 and lo < m < hi
    print("run_pdca18.py 自己テストOK(ブロック分割・アウトオブフォールドの分離・第2段階の交互作用式と欠損・対数損失)")


def run() -> dict:
    import race_model
    import build_features
    import run_pdca4
    from fetch_historical_results import RACE_CACHE_PATH, cache_to_feature_rows, load_json_cache
    from walk_forward_runner import linear_offset_fit_predict
    from race_model import DEFAULT_FEATURE_COLUMNS
    assert race_model.LABEL_KEY == "target" and build_features.HISTORY_WIN_LABEL == "target", "系統D(学習・履歴とも真の1着)の設定で実行する"
    races = load_json_cache(RACE_CACHE_PATH)
    hist = ra.History(races)
    # 同日・同場・同馬場の先行レースの索引(race_noが小さいものだけを渡す)
    day_idx: dict[tuple, list[tuple[int, dict]]] = defaultdict(list)
    for rid, r in races.items():
        day_idx[(r.get("race_date"), r.get("basho"), r.get("surface"))].append((int(rid[-2:]), r))
    bias_cache: dict[str, int] = {}

    def bias_of(rid: str) -> int:
        if rid not in bias_cache:
            r = races[rid]
            earlier = [x for no, x in day_idx[(r.get("race_date"), r.get("basho"), r.get("surface"))] if no < int(rid[-2:])]
            fb = ra.day_bias(earlier)["front_back"]
            bias_cache[rid] = 1 if fb == "前" else -1 if fb == "後" else 0
        return bias_cache[rid]

    jockey_of = {(rid, h["horse_id"]): h.get("jockey_id") for rid, r in races.items() for h in r.get("horses", []) if h.get("horse_id")}
    att_cache: dict[tuple, dict] = {}

    def att_of(row: dict) -> dict:
        key = (row["race_id"], row["horse_id"])
        if key not in att_cache:
            rid, d = row["race_id"], row["race_date"]
            hp = ra.horse_pace_history(hist, row["horse_id"], d)
            jid = jockey_of.get(key)
            jr = ra.jockey_place_rates(hist, jid, ra.course_key(races[rid]), d) if jid else None
            st = row.get("last_running_style")
            att_cache[key] = {"l3rank": hp["avg_l3_rank_last3"], "last_pace_num": LAST_PACE_NUM.get(hp["last_pace_class"]),
                              "silver_gap": jr["silver_gap"] if jr else None, "bias": bias_of(rid),
                              "front_flag": None if st is None else (1.0 if st in (0, 1) else 0.0),
                              "last_pace_class": hp["last_pace_class"]}
        return att_cache[key]

    label_of = {}
    for rid, r in races.items():
        rp = ra.race_pace(r)
        label_of[rid] = CLASSES.index(rp["pace_class"]) if rp else None
    race_feat_cache: dict[str, list[float]] = {}

    def race_feat(rid: str, rows: list[dict]) -> list[float]:
        if rid not in race_feat_cache:
            atts = [att_of(r) for r in rows]
            l3 = [a["l3rank"] for a in atts if a["l3rank"] is not None]
            lp = [a["last_pace_class"] for a in atts if a["last_pace_class"] is not None]
            fronts = [r.get("last_running_style") for r in rows if r.get("last_running_style") is not None]
            nan = float("nan")
            race_feat_cache[rid] = [float(len(rows)), rows[0].get("race_pace_load_ratio") if rows[0].get("race_pace_load_ratio") is not None else nan,
                                    float(sum(1 for s in fronts if s in (0, 1))), float(races[rid].get("distance_m") or nan),
                                    1.0 if races[rid].get("surface") == "turf" else 0.0, sum(l3) / len(l3) if l3 else nan,
                                    sum(1 for c in lp if c == CLASSES[0]) / len(lp) if lp else nan, sum(1 for c in lp if c == CLASSES[2]) / len(lp) if lp else nan,
                                    float(bias_of(rid))]
        return race_feat_cache[rid]

    rows_all = cache_to_feature_rows(races)
    windows = run_pdca4.build_windows_once(rows_all, rows_all)
    base_cols = list(DEFAULT_FEATURE_COLUMNS)
    test_rows, s1_diag = [], []
    for w in windows:
        by_race_tr, by_race_te = defaultdict(list), defaultdict(list)
        for r in w["train_matrix"]:
            by_race_tr[r["race_id"]].append(r)
        for r in w["test_matrix"]:
            by_race_te[r["race_id"]].append(r)
        feats = {rid: race_feat(rid, rs) for rid, rs in {**by_race_tr, **by_race_te}.items()}
        dates = {rid: rs[0]["race_date"] for rid, rs in by_race_tr.items()}
        oof = oof_stage1(list(by_race_tr), dates, feats, {r: label_of[r] for r in by_race_tr})
        tr_labeled = [r for r in by_race_tr if label_of[r] is not None]
        full = fit_stage1(np.array([feats[r] for r in tr_labeled], dtype=float), np.array([label_of[r] for r in tr_labeled]))
        te_ids = list(by_race_te)
        te_pred = dict(zip(te_ids, full(np.array([feats[r] for r in te_ids], dtype=float))))
        # 第1段階の診断(M3): 学習窓のクラス頻度を事前確率とした対数損失・最頻クラス基準の正解率
        prior = np.bincount([label_of[r] for r in tr_labeled], minlength=3) / len(tr_labeled)
        lab_te = [r for r in te_ids if label_of[r] is not None]
        s1_diag.append({"n": len(lab_te), "nll_model": float(np.mean([-math.log(max(te_pred[r][label_of[r]], 1e-12)) for r in lab_te])),
                        "nll_prior": float(np.mean([-math.log(prior[label_of[r]]) for r in lab_te])),
                        "acc_model": float(np.mean([int(np.argmax(te_pred[r])) == label_of[r] for r in lab_te])),
                        "acc_majority": float(np.mean([label_of[r] == int(np.argmax(prior)) for r in lab_te]))})
        l3_vals = [att_of(r)["l3rank"] for r in w["train_matrix"] if att_of(r)["l3rank"] is not None]
        l3_mean = sum(l3_vals) / len(l3_vals)

        def enrich(matrix, preds):
            return [stage2_row(r, att_of(r), preds[r["race_id"]][0], preds[r["race_id"]][2], l3_mean) for r in matrix]
        tr2, te2 = enrich(w["train_matrix"], oof), enrich(w["test_matrix"], te_pred)
        hl = HALF_LIFE
        pD = linear_offset_fit_predict(w["train_matrix"], w["test_matrix"], base_cols, hl)
        pE0 = linear_offset_fit_predict(tr2, te2, base_cols + ATT_COLS, hl)
        pE1 = linear_offset_fit_predict(tr2, te2, base_cols + ATT_COLS + INT_COLS, hl)
        for r, a, b, c in zip(w["test_matrix"], pD, pE0, pE1):
            test_rows.append({"race_id": r["race_id"], "target": r["target"], "pD": float(a), "pE0": float(b), "pE1": float(c)})
        print(f"[窓 {w['train_end']}] 第1段階・D/E0/E1 学習・予測完了", flush=True)
    # 整合性: DがD①と一致
    cache_d = json.load(open(run_pdca4.preds_cache_path("pdca9", "win", "win"), encoding="utf-8"))
    name = next(k for k in cache_d["scopes"]["全レース版"]["models"] if k.startswith("①"))
    ref = [r["model_prob"] for wd in cache_d["scopes"]["全レース版"]["models"][name] for r in wd["test"]]
    mine = [r["pD"] for r in test_rows]
    integrity = {"n": len(mine), "n_ref": len(ref), "max_abs_diff": max(abs(a - b) for a, b in zip(mine, ref)) if len(mine) == len(ref) else None}
    integrity["ok"] = integrity["max_abs_diff"] is not None and integrity["max_abs_diff"] <= 1e-9
    by_race = defaultdict(list)
    for r in test_rows:
        by_race[r["race_id"]].append(r)
    L = {rid: {k: win_nll(hs, k) for k in ("pD", "pE0", "pE1")} for rid, hs in by_race.items()}
    L = {rid: v for rid, v in L.items() if v["pD"] is not None}
    n = len(L)
    m1 = paired_ci([v["pE1"] - v["pE0"] for v in L.values()])
    m2 = paired_ci([v["pE0"] - v["pD"] for v in L.values()])
    tot = sum(d["n"] for d in s1_diag)
    return {"integrity": integrity, "n_races": n, "nll": {k: sum(v[k] for v in L.values()) / n for k in ("pD", "pE0", "pE1")},
            "M1_E1_minus_E0": {"mean": m1[0], "ci_low": m1[1], "ci_high": m1[2], "improved": m1[2] < 0},
            "M2_E0_minus_D": {"mean": m2[0], "ci_low": m2[1], "ci_high": m2[2], "improved": m2[2] < 0},
            "M3_stage1": {"n": tot, "nll_model": sum(d["nll_model"] * d["n"] for d in s1_diag) / tot, "nll_prior": sum(d["nll_prior"] * d["n"] for d in s1_diag) / tot,
                          "acc_model": sum(d["acc_model"] * d["n"] for d in s1_diag) / tot, "acc_majority": sum(d["acc_majority"] * d["n"] for d in s1_diag) / tot, "windows": s1_diag}}


def print_report(o: dict) -> None:
    i = o["integrity"]
    print(f"\n整合性(D=D①): {'OK' if i['ok'] else 'NG'} (n={i['n']}/{i['n_ref']}, 最大絶対差={i['max_abs_diff']})")
    print(f"\n### 勝ち馬の対数損失(Test、{o['n_races']}レース。小さいほど良い)")
    print(f"| D(基準) | E0(+属性4) | E1(+2段階の交互作用4) |\n|---|---|---|\n| {o['nll']['pD']:.5f} | {o['nll']['pE0']:.5f} | {o['nll']['pE1']:.5f} |")
    for name, key, hyp in (("M1 E1−E0(H1: 2段階の効果)", "M1_E1_minus_E0", "H1"), ("M2 E0−D(H2: 属性の効果)", "M2_E0_minus_D", "H2")):
        m = o[key]
        print(f"- **{name}**: {m['mean']:+.5f} [{m['ci_low']:+.5f}, {m['ci_high']:+.5f}] → {'改善あり(' + hyp + '支持)' if m['improved'] else '検出可能な改善なし'}")
    s = o["M3_stage1"]
    print(f"- **M3 第1段階(ペース区分、{s['n']}レース)**: 対数損失 モデル{s['nll_model']:.4f} / 事前確率{s['nll_prior']:.4f}、正解率 モデル{s['acc_model']:.1%} / 最頻クラス{s['acc_majority']:.1%}")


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
