#!/usr/bin/env python3
"""PDCA#12: ラベル是正(target_mod→真の1着)の再評価。事前登録は PDCA_LOG.md「PDCA#12 事前登録」。

3系統(補正幅の分解のため):
  A: 旧モデル(旧ラベル学習)×旧評価ラベル   = 報告済み値の再現(#8/#10。#11はAなし)
  B: 旧モデル(旧ラベル学習)×真の1着で評価  = 評価の是正のみ(旧キャッシュを紐付けで再評価)
  D: (PDCA#13) Cに加え履歴の勝率特徴量も真の1着に統一(`--hist-label win`で学習したキャッシュが必要)
  C: 新モデル(真の1着で学習)×真の1着で評価 = 完全是正(`python3 run_pdca4.py --cache-preds --features pdca9 --label win`で学習したキャッシュが必要)
再評価の検定(事前登録): #8上限Valid選定(12) + #10条件絞り込み(54) + #11券種(18、Aなし) = 84。再学習・新規仮説は無し。
使い方: python3 run_pdca12.py [--systems A,B,C] [--json out.json] / --selftest
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from statistics import NormalDist

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import race_model  # noqa: E402
import run_pdca4  # noqa: E402
import run_pdca10  # noqa: E402
import run_pdca11  # noqa: E402

SYSTEMS = {"A": ("mod", "mod"), "B": ("mod", "win"), "C": ("win", "win")}  # (学習ラベル, 評価ラベル)
FEATURES = "pdca9"
# PDCA#13: 履歴特徴量の勝ち定義まで真の1着へ統一した系統D(学習・評価ラベルはCと同じ)。A〜Cの履歴ラベルは旧定義(mod)。
SYSTEMS_13 = {"D": ("win", "win")}
HIST_OF = {"A": "mod", "B": "mod", "C": "mod", "D": "win"}


def _set_eval(label: str) -> None:
    run_pdca4.EVAL_LABEL_KEY = run_pdca4.LABEL_TO_KEY[label]


def run_system(name: str) -> dict:
    """1系統の84(Aは66)検定を実行し、{検定キー: {roi, base_roi, adopt, ci_low, ci_high, n}}を返す。"""
    train_label, eval_label = {**SYSTEMS, **SYSTEMS_13}[name]
    hist = HIST_OF[name]
    path = run_pdca4.preds_cache_path(FEATURES, train_label, hist)
    if not path.exists():
        raise SystemExit(f"系統{name}の予測キャッシュ({path.name})が無い。先に`python3 run_pdca4.py --cache-preds "
                         f"--features {FEATURES} --label {train_label} --hist-label {hist}`で学習すること(約25〜33分)")
    _set_eval(eval_label)
    out: dict[str, dict] = {}
    cache = run_pdca4.load_or_build_cache(FEATURES, False, train_label, hist)
    base_by_scope: dict[str, float] = {}
    for r in run_pdca4.evaluate_from_cache(cache):
        if r["model"].startswith("ベースライン"):
            base_by_scope[r["scope"]] = r["roi"]
    for r in run_pdca4.evaluate_from_cache(cache):
        if r["model"].startswith("ベースライン") or "roi" not in r:
            continue
        out[f"#8|{r['scope']}|{r['model']}|{r['variant']}"] = {
            "roi": r["roi"], "base_roi": base_by_scope[r["scope"]], "adopt": r["adopt"],
            "ci_low": r.get("ci_low"), "ci_high": r.get("ci_high"), "n": r["n_bets"]}
    for r in run_pdca10.run(FEATURES, train_label, hist):
        key = f"#10|{r['hyp']}|{r['model']}"
        if "roi" in r:
            out[key] = {"roi": r["roi"], "base_roi": r["base_roi"], "adopt": r["adopt"],
                        "ci_low": r.get("ci_low"), "ci_high": r.get("ci_high"), "n": r["n_bets"]}
        else:  # 賭け数不足で算出不能: 事前登録の検定数(分母)から落とさず、不採用として明示的に残す
            out[key] = {"roi": None, "base_roi": None, "adopt": False, "ci_low": None, "ci_high": None,
                        "n": r["n_bets"], "uncomputable": r.get("note", "算出不能")}
    if name != "A":  # #11の払戻評価は評価ラベルに依存しない(較正誤差のみ真の1着)。Aは該当なし
        rh, payouts, surface_of, _, _ = run_pdca11.load_inputs(FEATURES, train_label, hist)
        rows, _ = run_pdca11.evaluate(rh, payouts, surface_of)
        for r in rows:
            if "roi" in r:
                out[f"#11|{r['scope']}|{r['ticket']}|{r['rule']}"] = {
                    "roi": r["roi"], "base_roi": r["base_roi"], "adopt": r["adopt"],
                    "ci_low": r.get("ci_low"), "ci_high": r.get("ci_high"), "n": r["n_races"]}
    return out


def approx_p(roi: float, base_roi: float, ci_low: float, ci_high: float) -> float:
    """ROI差の両側p値(CI幅から逆算した正規近似。概算)。"""
    se = (ci_high - ci_low) / (2 * 1.96)
    return 2 * (1 - NormalDist().cdf(abs((roi - base_roi) / se))) if se > 0 else 1.0


def summarize(results: dict[str, dict]) -> str:
    lines = []
    fam = lambda k: k.split("|", 1)[0]  # noqa: E731
    for family in ("#8", "#10", "#11"):
        lines.append(f"\n#### {family}(登録検定数: " + ", ".join(
            f"{s}={sum(1 for k in results[s] if fam(k) == family)}" for s in results) + ")")
        lines.append("| 系統 | 検定数(うち算出不能) | 平均ROI | 平均基準ROI | 平均(ROI-基準) | 採用True |")
        lines.append("|---|---|---|---|---|---|")
        for s, res in results.items():
            all_ks = [k for k in res if fam(k) == family]
            ks = [k for k in all_ks if res[k]["roi"] is not None]
            if not ks:
                lines.append(f"| {s} | {len(all_ks)}({len(all_ks)}) | - | - | - | - |")
                continue
            m = lambda f: sum(f(res[k]) for k in ks) / len(ks)  # noqa: E731
            lines.append(f"| {s} | {len(all_ks)}({len(all_ks) - len(ks)}) | {m(lambda v: v['roi']):.1%} | {m(lambda v: v['base_roi']):.1%} | "
                         f"{m(lambda v: v['roi'] - v['base_roi']) * 100:+.1f}pt | {sum(1 for k in ks if res[k]['adopt'])} |")
    if "A" in results and "B" in results:
        common = [k for k in results["A"] if k in results["B"] and k.startswith(("#8", "#10"))
                  and results["A"][k]["roi"] is not None and results["B"][k]["roi"] is not None]
        if common:
            d = [(results["A"][k]["roi"] - results["B"][k]["roi"]) for k in common]
            db = [(results["A"][k]["base_roi"] - results["B"][k]["base_roi"]) for k in common]
            lines.append(f"\n**評価是正の補正幅 ROI(A)-ROI(B)**(#8・#10の共通{len(common)}検定): 平均{sum(d)/len(d)*100:+.1f}pt "
                         f"(最小{min(d)*100:+.1f}〜最大{max(d)*100:+.1f})、基準ROIの平均補正幅{sum(db)/len(db)*100:+.1f}pt")
    if "B" in results and "C" in results:
        common = [k for k in results["B"] if k in results["C"]
                  and results["B"][k]["roi"] is not None and results["C"][k]["roi"] is not None]
        d = [(results["B"][k]["roi"] - results["C"][k]["roi"]) for k in common]
        lines.append(f"**学習ラベル是正の効果 ROI(B)-ROI(C)**(共通{len(common)}検定): 平均{sum(d)/len(d)*100:+.1f}pt "
                     f"(最小{min(d)*100:+.1f}〜最大{max(d)*100:+.1f})")
    if "C" in results and "D" in results:  # PDCA#13: 履歴ラベル是正の効果(同一検定のペア、算出可能なもののみ)
        for family in ("#8", "#10", "#11"):
            ks = [k for k in results["C"] if k in results["D"] and fam(k) == family
                  and results["C"][k]["roi"] is not None and results["D"][k]["roi"] is not None]
            if ks:
                d = sorted((results["D"][k]["roi"] - results["D"][k]["base_roi"])
                           - (results["C"][k]["roi"] - results["C"][k]["base_roi"]) for k in ks)
                med = d[len(d) // 2] if len(d) % 2 else (d[len(d) // 2 - 1] + d[len(d) // 2]) / 2
                lines.append(f"**履歴ラベル是正の効果 D−C (ROI−基準の差)** {family}(共通{len(ks)}検定): "
                             f"平均{sum(d) / len(d) * 100:+.1f}pt、中央値{med * 100:+.1f}pt(最小{d[0] * 100:+.1f}〜最大{d[-1] * 100:+.1f})")
    for s, res in results.items():
        hits = [(k, v) for k, v in res.items() if v["adopt"]]
        if hits:
            k_total = len(res)  # 登録検定数(算出不能を含む。事前登録の分母)
            lines.append(f"\n系統{s}の採用True({len(hits)}/{k_total}):")
            for k, v in hits:
                p = approx_p(v["roi"], v["base_roi"], v["ci_low"], v["ci_high"]) if v["ci_low"] is not None else float("nan")
                lines.append(f"- {k}: ROI {v['roi']:.1%}(基準{v['base_roi']:.1%})、CI[{v['ci_low']:+.1%},{v['ci_high']:+.1%}]、"
                             f"概算p={p:.3f}、Bonferroni(×{k_total})補正後p={min(1.0, p * k_total):.2f}")
    return "\n".join(lines)


def selftest() -> None:
    assert abs(approx_p(0.10, 0.0, 0.0, 0.20) - 0.05) < 0.002, "CI下限=0(差=中点)のとき概算pは約0.05"
    assert approx_p(0.0, 0.0, -0.1, 0.1) == 1.0
    res = {"A": {"#8|x": {"roi": 1.0, "base_roi": 0.9, "adopt": False, "ci_low": -.1, "ci_high": .3, "n": 5},
                 "#10|y": {"roi": 1.1, "base_roi": 0.9, "adopt": False, "ci_low": -.1, "ci_high": .3, "n": 5}},
           "B": {"#8|x": {"roi": 0.8, "base_roi": 0.8, "adopt": False, "ci_low": -.1, "ci_high": .3, "n": 5},
                 "#10|y": {"roi": 0.9, "base_roi": 0.8, "adopt": True, "ci_low": .01, "ci_high": .3, "n": 5}}}
    txt = summarize(res)
    # ROI(A)-ROI(B): #8は1.0-0.8、#10は1.1-0.9で共に+20pt。基準ROIの補正幅は0.9-0.8=+10pt
    assert "平均+20.0pt" in txt and "基準ROIの平均補正幅+10.0pt" in txt, txt
    assert "系統Bの採用True(1/2)" in txt and "Bonferroni(×2)" in txt, txt
    res["B"]["#10|z"] = {"roi": None, "base_roi": None, "adopt": False, "ci_low": None, "ci_high": None, "n": 1, "uncomputable": "賭け数不足"}
    res["A"]["#10|z"] = dict(res["B"]["#10|z"])
    txt2 = summarize(res)
    assert "| B | 2(1) |" in txt2, txt2  # #10の登録検定数2(y,z)のうち算出不能1(z)を明示
    assert "Bonferroni(×3)" in txt2, "算出不能も分母に含める(登録検定数: x,y,zの3件)"
    assert SYSTEMS == {"A": ("mod", "mod"), "B": ("mod", "win"), "C": ("win", "win")}
    # PDCA#13: 系統D(履歴ラベルも真の1着)とCのペア比較
    assert SYSTEMS_13 == {"D": ("win", "win")} and HIST_OF == {"A": "mod", "B": "mod", "C": "mod", "D": "win"}
    cd = {"C": {"#8|x": {"roi": 0.80, "base_roi": 0.78, "adopt": False, "ci_low": -.1, "ci_high": .1, "n": 5},
                "#8|w": {"roi": 0.70, "base_roi": 0.78, "adopt": False, "ci_low": -.1, "ci_high": .1, "n": 5},
                "#8|u": {"roi": None, "base_roi": None, "adopt": False, "ci_low": None, "ci_high": None, "n": 0, "uncomputable": "x"}},
          "D": {"#8|x": {"roi": 0.84, "base_roi": 0.78, "adopt": False, "ci_low": -.1, "ci_high": .1, "n": 5},
                "#8|w": {"roi": 0.74, "base_roi": 0.78, "adopt": False, "ci_low": -.1, "ci_high": .1, "n": 5},
                "#8|u": {"roi": None, "base_roi": None, "adopt": False, "ci_low": None, "ci_high": None, "n": 0, "uncomputable": "x"}}}
    t3 = summarize(cd)
    assert "D−C" in t3 and "共通2検定" in t3 and "平均+4.0pt" in t3, t3  # 算出不能(u)は除く。差=+4pt, +4pt
    print("run_pdca12.py 自己テストOK(系統定義・概算p・補正幅の集計)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--systems", default="A,B,C,D")
    ap.add_argument("--json")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        sys.exit(0)
    results = {}
    for name in a.systems.split(","):
        results[name] = run_system(name)
        print(f"[系統{name}] {len(results[name])}検定 完了", flush=True)
    race_model.LABEL_KEY = "target"
    print(summarize(results))
    if a.json:
        open(a.json, "w", encoding="utf-8").write(json.dumps(results, ensure_ascii=False, default=str))
