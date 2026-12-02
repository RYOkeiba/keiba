#!/usr/bin/env python3
"""heartbeat（欠落検知の最小実装）。スケジュール実行が猶予内に記録されているかを判定する。決定的（判定部）。

- 入力: 対象ワークフローの実行記録（GitHub API の workflow_runs の一覧。event, created_at, conclusion を使う）。
- 判定: 現在時刻から window_h 時間以内に、event == 'schedule' の実行記録が1件以上あるか。
- 無ければ problem を返す（終了コード 1）。自動修正はしない（Issue の起票は workflow 側）。
"""
from __future__ import annotations
import argparse
import json
import sys
from datetime import datetime, timedelta, timezone

TARGETS = [{"workflow": "alpha_factory.yml", "name": "alpha factory research", "window_h": 26}]


def parse(ts: str) -> datetime:
    t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def check(runs: list[dict], now: datetime, window_h: int) -> dict:
    cutoff = now - timedelta(hours=window_h)
    recent = [r for r in runs if r.get("event") == "schedule" and parse(r["created_at"]) >= cutoff]
    if recent:
        last = max(parse(r["created_at"]) for r in recent)
        return {"ok": True, "last_scheduled_run": last.isoformat(), "window_h": window_h}
    return {"ok": False, "problem": f"過去{window_h}時間以内に schedule の実行記録がない",
            "window_h": window_h, "checked_at": now.isoformat()}


def selftest() -> None:
    now = datetime(2026, 12, 2, 17, 30, tzinfo=timezone.utc)
    fresh = [{"event": "schedule", "created_at": (now - timedelta(hours=5)).isoformat()}]
    assert check(fresh, now, 26)["ok"], "直近の schedule があれば正常"
    old = [{"event": "schedule", "created_at": (now - timedelta(hours=40)).isoformat()}]
    assert not check(old, now, 26)["ok"], "猶予を過ぎた schedule は欠落"
    manual = [{"event": "workflow_dispatch", "created_at": (now - timedelta(hours=1)).isoformat()}]
    assert not check(manual, now, 26)["ok"], "手動実行は schedule の代わりにならない"
    assert not check([], now, 26)["ok"], "記録が無ければ欠落"
    print("heartbeat.py 自己テストOK（猶予内の schedule・猶予超過・手動の除外・記録なし）")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--runs-json", help="対象ワークフローの workflow_runs 配列（JSON ファイル）")
    ap.add_argument("--workflow", default=TARGETS[0]["workflow"])
    ap.add_argument("--window-h", type=int, default=TARGETS[0]["window_h"])
    ap.add_argument("--out", help="結果 JSON の出力先")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        return 0
    runs = json.load(open(a.runs_json, encoding="utf-8")) if a.runs_json else []
    res = {"workflow": a.workflow, **check(runs, datetime.now(timezone.utc), a.window_h)}
    text = json.dumps(res, ensure_ascii=False, indent=1)
    if a.out:
        open(a.out, "w", encoding="utf-8").write(text + "\n")
    print(text)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
