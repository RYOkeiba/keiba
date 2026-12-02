#!/usr/bin/env python3
"""自己監視（設計 11節 #1）。工程ごとの最終成功時刻（status.json）を読み、期限切れ・失敗を検知する。決定的・ネットワーク不使用。

status.json の形式: {"jobs": {"<工程名>": {"last_success": "<ISO8601>", "last_result": "success|failure"}}}
期限（max_age_hours）は工程ごとに定義（DEFAULT_MAX_AGE_H）。検知結果は JSON で出力し、異常があれば終了コード 1。
"""
from __future__ import annotations
import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_MAX_AGE_H = {
    "collection": 6,      # 収集ディスパッチ（5分おき）
    "watchdog": 4,        # 死活監視（3時間おき）
    "alpha_research": 26, # 日次（01:17 JST）
    "deploy": 48,         # モニター公開（変更時）
    "loop_register": 26,  # L2 日次
}
STATUS = Path(__file__).resolve().parents[2] / "monitor/public/loop/status.json"


def parse(ts: str) -> datetime:
    t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def check(status: dict, now: datetime, max_age_h: dict = DEFAULT_MAX_AGE_H) -> dict:
    problems = []
    jobs = status.get("jobs", {})
    for name in sorted(max_age_h):
        j = jobs.get(name)
        if j is None:
            problems.append({"job": name, "problem": "記録なし（工程が一度も成功していない、または記録が欠落）"})
            continue
        if j.get("last_result") != "success":
            problems.append({"job": name, "problem": f"直近の結果が失敗（{j.get('last_result')}）"})
        age = now - parse(j["last_success"])
        if age > timedelta(hours=max_age_h[name]):
            problems.append({"job": name, "problem": f"最終成功から {age.total_seconds()/3600:.1f} 時間（基準 {max_age_h[name]} 時間）"})
    return {"ok": not problems, "problems": problems, "checked_at": now.isoformat()}


def selftest() -> None:
    now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
    fresh = {"jobs": {k: {"last_success": now.isoformat(), "last_result": "success"} for k in DEFAULT_MAX_AGE_H}}
    assert check(fresh, now)["ok"], "全て新鮮なら正常"
    stale = json.loads(json.dumps(fresh))
    stale["jobs"]["collection"]["last_success"] = (now - timedelta(hours=7)).isoformat()
    r = check(stale, now)
    assert not r["ok"] and any(p["job"] == "collection" for p in r["problems"]), r
    failed = json.loads(json.dumps(fresh))
    failed["jobs"]["deploy"]["last_result"] = "failure"
    assert any("失敗" in p["problem"] for p in check(failed, now)["problems"]), "失敗の検知"
    missing = {"jobs": {k: v for k, v in fresh["jobs"].items() if k != "watchdog"}}
    assert any(p["job"] == "watchdog" for p in check(missing, now)["problems"]), "欠落の検知"
    print("health.py 自己テストOK（期限切れ・失敗・欠落の検知）")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--status", default=str(STATUS))
    a = ap.parse_args()
    if a.selftest:
        selftest()
        sys.exit(0)
    p = Path(a.status)
    if not p.exists():
        out = {"ok": False, "problems": [{"job": "*", "problem": "status.json が無い（自己監視が記録を取れていない）"}]}
    else:
        out = check(json.loads(p.read_text(encoding="utf-8")), datetime.now(timezone.utc))
    print(json.dumps(out, ensure_ascii=False, indent=1))
    sys.exit(0 if out["ok"] else 1)
