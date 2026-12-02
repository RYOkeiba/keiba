#!/usr/bin/env python3
"""安全弁（設計 11節 #9）。反映した改善の実績を監視し、悪化が続けば切り戻しを推奨、異常が連続すれば自律改善を停止する。決定的。

規則（固定。変更は持ち主判断）:
- 切り戻し推奨: 反映後の観測値が、反映前の基準値より tolerance 以上悪い状態が rollback_after 回連続。
- 停止（halt）: 切り戻し推奨が halt_after 回に達する（改善が繰り返し悪化）。停止フラグ monitor/public/loop/halt.json を立て、自律反映を止める。
- 停止の解除は持ち主（人）のみ。本スクリプトは解除しない。
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

ROLLBACK_AFTER = 3
HALT_AFTER = 2
TOLERANCE = 0.02  # 指標（回収率などの比率）の許容悪化幅


def evaluate(baseline: float, observations: list[float], tolerance: float = TOLERANCE,
             rollback_after: int = ROLLBACK_AFTER, halt_after: int = HALT_AFTER) -> dict:
    run = 0
    rollbacks = 0
    worst_run = 0
    for v in observations:
        if v < baseline - tolerance:
            run += 1
            worst_run = max(worst_run, run)
        else:
            run = 0
        if run == rollback_after:
            rollbacks += 1
            run = 0  # 切り戻し推奨を出したら計数をリセット（次の悪化を数える）
    if rollbacks >= halt_after:
        action = "halt"
    elif rollbacks >= 1:
        action = "rollback"
    else:
        action = "keep"
    return {"action": action, "rollback_recommendations": rollbacks, "longest_bad_run": worst_run,
            "baseline": baseline, "n_observations": len(observations)}


def selftest() -> None:
    assert evaluate(1.0, [1.0, 0.99, 1.01])["action"] == "keep", "許容内は維持"
    assert evaluate(1.0, [0.9, 0.9])["action"] == "keep", "連続が足りないうちは維持"
    assert evaluate(1.0, [0.9, 0.9, 0.9])["action"] == "rollback", "3回連続で切り戻し推奨"
    r = evaluate(1.0, [0.9] * 6)
    assert r["action"] == "halt" and r["rollback_recommendations"] == 2, r
    assert evaluate(1.0, [0.9, 0.9, 1.0, 0.9, 0.9])["action"] == "keep", "途中で回復すると連続は途切れる"
    print("safety.py 自己テストOK（許容・連続判定・切り戻し推奨・停止）")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--baseline", type=float)
    ap.add_argument("--observations", default="")
    ap.add_argument("--halt-file", default=str(Path(__file__).resolve().parents[2] / "monitor/public/loop/halt.json"))
    ap.add_argument("--write-halt", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest(); sys.exit(0)
    obs = [float(x) for x in a.observations.split(",") if x]
    out = evaluate(a.baseline, obs)
    print(json.dumps(out, ensure_ascii=False))
    if out["action"] == "halt" and a.write_halt:
        Path(a.halt_file).write_text(json.dumps({"halted": True, "reason": out, "release": "人（持ち主）のみ解除可"}, ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit(0)
