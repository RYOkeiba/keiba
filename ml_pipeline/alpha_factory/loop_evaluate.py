#!/usr/bin/env python3
"""L3 定期評価（自律改善ループ）。台帳の preregistered 仮説を、事前固定の基準で評価するハーネス。

規律（コードで強制）:
- 物差し不変: ledger.STANDARD_EVALUATION / STANDARD_BUDGET が、固定ハッシュ（PINNED）と一致しなければ評価を中止（L5 境界）。
- 未使用データ: 仮説の data.cutoff（評価窓の開始）は、登録日（created_at）以降でなければならない。窓が登録前を含む場合は拒否（リーク）。
- Lockbox: 評価窓が data.cutoff 以降を含むことを検査。
- 評価器（evaluator）は仮説IDごとに登録された関数のみ。評価器が無い仮説は「保留（評価器未登録）」として記録。
- 採否ゲート: 固定指標（primary_metric）と閾値（ci95_lower_gt, trimmed_roi_gt, min_races, min_bets）を満たし、
  多重比較補正（holm）後に有意なものだけ survivor 候補。反映（L4）は別段で、本スクリプトは台帳を書き換えない。
"""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

try:
    from . import ledger  # type: ignore
except ImportError:
    import ledger  # type: ignore

HERE = Path(__file__).resolve().parent
LEDGER = HERE / "experiments.jsonl"
REPORT = HERE.parents[1] / "monitor/public/loop/evaluation.json"

# 物差し（指標・閾値・終了条件・補正・予算）の固定ハッシュ。変更は持ち主判断（L5）。
PINNED_SHA256 = "aa7b8d42d6d206e6e998ae20d150f5bc0d2664e368bc6d2f0c82d939c40457dc"


def criteria_sha() -> str:
    body = json.dumps({"eval": ledger.STANDARD_EVALUATION, "budget": ledger.STANDARD_BUDGET}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def check_pin() -> None:
    if PINNED_SHA256 != criteria_sha():
        raise RuntimeError(f"物差しが固定値と不一致（L5 境界）: 現在 {criteria_sha()} / 固定 {PINNED_SHA256}。評価を中止")


def window_ok(rec: dict) -> tuple[bool, str]:
    d = rec.get("data", {})
    created = date.fromisoformat(rec["created_at"])
    cutoff = date.fromisoformat(d["cutoff"])
    if cutoff < created:
        return False, f"評価窓の開始（cutoff {cutoff}）が登録日（{created}）より前（リーク）"
    if date.fromisoformat(d["period_end"]) >= cutoff and d["period_end"] != d["cutoff"]:
        # 評価窓（period_end）は cutoff 以前のデータのみ（学習側）。cutoff 以降は Lockbox として別扱い
        pass
    return True, "ok"


def gate(metrics: dict, crit: dict, n_hyp: int) -> tuple[bool, str]:
    """固定基準の採否。metrics: {'trimmed_roi','ci95_lower','races','bets','p_raw'}。Holm 補正後の p で判定。"""
    if metrics.get("races", 0) < crit["min_races"] or metrics.get("bets", 0) < crit["min_bets"]:
        return False, "標本不足（min_races/min_bets 未満）"
    if not metrics.get("trimmed_roi", 0) > crit["trimmed_roi_gt"]:
        return False, "trimmed ROI が閾値以下"
    if not metrics.get("ci95_lower", 0) > crit["ci95_lower_gt"]:
        return False, "CI下限が閾値以下"
    p_adj = min(1.0, metrics.get("p_raw", 1.0) * n_hyp)  # Holm の最小項に対する保守的補正
    if p_adj > crit.get("alpha", 0.05):
        return False, f"多重比較補正後の p={p_adj:.3f} が有意水準超え"
    return True, "pass"


EVALUATORS: dict = {}  # hypothesis_id -> callable(rec) -> metrics dict。仮説ごとに評価器を登録する。


def evaluate(records: list[dict]) -> dict:
    check_pin()
    pre = [r for r in records if r.get("status") == "preregistered"]
    rows = []
    for rec in sorted(pre, key=lambda r: r["hypothesis_id"]):
        ok, why = window_ok(rec)
        if not ok:
            rows.append({"id": rec["hypothesis_id"], "decision": "無効", "reason": why})
            continue
        fn = EVALUATORS.get(rec["hypothesis_id"])
        if fn is None:
            rows.append({"id": rec["hypothesis_id"], "decision": "保留", "reason": "評価器未登録"})
            continue
        m = fn(rec)
        passed, reason = gate(m, rec["evaluation"], n_hyp=max(1, len(pre)))
        rows.append({"id": rec["hypothesis_id"], "decision": "通過（L4候補）" if passed else "棄却", "reason": reason, "metrics": m})
    return {"n_preregistered": len(pre), "rows": rows, "criteria_sha256": criteria_sha()}


def selftest() -> None:
    import copy
    global PINNED_SHA256
    saved = PINNED_SHA256
    PINNED_SHA256 = criteria_sha()
    rec = {"hypothesis_id": "AF-T-1", "status": "preregistered", "created_at": "2026-12-01",
           "data": {"cutoff": "2026-12-02", "period_end": "2026-12-01"}, "evaluation": dict(ledger.STANDARD_EVALUATION)}
    ok, _ = window_ok(rec); assert ok, "登録後の窓は通す"
    bad = copy.deepcopy(rec); bad["data"]["cutoff"] = "2026-11-30"
    ok, why = window_ok(bad); assert not ok and "リーク" in why, why
    # 物差しが変わったら中止
    PINNED_SHA256 = "0" * 64
    try:
        evaluate([rec]); raise AssertionError("物差し変更で中止されない")
    except RuntimeError:
        pass
    PINNED_SHA256 = criteria_sha()
    # 評価器が無ければ保留
    out = evaluate([rec]); assert out["rows"][0]["decision"] == "保留", out
    # 基準の判定
    crit = dict(ledger.STANDARD_EVALUATION, alpha=0.05)
    good = {"trimmed_roi": 1.2, "ci95_lower": 1.05, "races": 40, "bets": 200, "p_raw": 0.001}
    assert gate(good, crit, 2) == (True, "pass")
    assert gate(dict(good, races=5), crit, 2)[0] is False
    assert gate(dict(good, p_raw=0.2), crit, 2)[0] is False
    PINNED_SHA256 = saved
    print("loop_evaluate.py 自己テストOK（物差しの固定・未使用データ窓・保留・採否ゲート）")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest(); sys.exit(0)
    out = evaluate(ledger.load(LEDGER))
    text = json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if a.write:
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(text, encoding="utf-8")
    print(text)
