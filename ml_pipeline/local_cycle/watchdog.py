"""Independent LOCAL schedule/heartbeat decision (no network or writes)."""
import argparse
from datetime import datetime, timedelta, time
import json
from pathlib import Path

from .lifecycle import JST, when

ISSUE = "[自動] LOCAL paper cycle の定期実行またはハートビート未着"
START_GRACE = timedelta(minutes=40)
HEARTBEAT_MAX = timedelta(minutes=75)


def due_slots(day):
    yield datetime.combine(day,time(9,50),JST)
    for hour in range(10,23):
        for minute in (10,40):
            yield datetime.combine(day,time(hour,minute),JST)


def inspect(now, runs, heartbeat, issues):
    now = now.astimezone(JST)
    due = [slot for slot in due_slots(now.date()) if START_GRACE <= (now-slot) <= HEARTBEAT_MAX]
    if not due:
        return {"status":"outside_due_window","open_issue":False}
    latest = due[-1]
    observations = []
    for run in runs:
        try:
            stamp = when(run["createdAt"])
            if (run["event"]=="schedule" and run["headBranch"]=="main"
                    and latest <= stamp <= now and type(run["databaseId"]) is int):
                observations.append(run)
        except (KeyError, TypeError, ValueError):
            continue
    if not observations:
        status = "missing_schedule"
    else:
        known = {str(r["databaseId"]) for r in observations}
        try:
            stamp = when(heartbeat["finished_at"])
            fresh = (latest <= stamp <= now and now - stamp <= HEARTBEAT_MAX and
                     str(heartbeat["run_id"]) in known and heartbeat["writes_enabled"] is True)
        except (KeyError, TypeError, ValueError):
            fresh = False
        if fresh:
            status = "received"
        elif any(r.get("status") != "completed" for r in observations):
            status = "scheduled_in_progress"
        else:
            status = "missing_heartbeat"
    return {"status":status,"due_since":latest.isoformat(),
            "open_issue": status in ("missing_schedule","missing_heartbeat") and
                not any(i.get("title")==ISSUE and i.get("state")=="OPEN" for i in issues)}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--runs",type=Path,required=True)
    p.add_argument("--heartbeat",type=Path,required=True)
    p.add_argument("--issues",type=Path,required=True)
    p.add_argument("--now")
    a=p.parse_args()
    parse=lambda path: json.loads(path.read_text(encoding="utf8")) if path.exists() else None
    now=when(a.now) if a.now else datetime.now(JST)
    print(json.dumps(inspect(now,parse(a.runs) or [],parse(a.heartbeat) or {},parse(a.issues) or []),ensure_ascii=False))


if __name__ == "__main__":
    main()
