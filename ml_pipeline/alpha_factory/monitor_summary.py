"""Read-only, bounded display adapter for an alpha summary artifact."""
from __future__ import annotations
import argparse
import json
import math
import os
import tempfile
from datetime import datetime
from pathlib import Path

EXECUTIONS = {"COMPLETE", "SKIPPED_NO_CACHE", "SKIPPED_COMPLETED_FAMILY"}
STATES = {"BATCH_COMPLETE", "DATA_EXHAUSTED", "REVIEW_REQUIRED"}
FILTERS = {"all", "turf", "dirt", "graded"}
RULES = {"all", "top1", "top2"}


def integer(n, low=0, high=100):
    if type(n) is not int or not low <= n <= high:
        raise ValueError("invalid count")
    return n


def numeric(n, minimum=0):
    if type(n) not in (int, float) or not math.isfinite(n) or n < minimum:
        raise ValueError("invalid metric")
    return n


def timestamp(value):
    if not value:
        return None
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timezone required")
    return dt.isoformat()


def empty(status="UNAVAILABLE", last_run_at=None, conclusion=None):
    return {"execution": status, "state": None, "batch": None,
            "n_hypotheses": None, "n_killed": None, "n_survivors": None,
            "survivors": [], "data_exhausted": None, "zero_streak": None,
            "last_run_at": last_run_at, "last_conclusion": conclusion,
            "summary_run_at": None, "source_run_id": None,
            "research_only": True}


def read_alpha_summary(path=None, run_at=None, run_id=None,
                       last_run_at=None, conclusion=None):
    """Reject malformed/inconsistent artifacts and return explicit unavailable state.
    Never render arbitrary strings or arbitrary source URLs from the artifact.
    """
    try:
        latest = timestamp(last_run_at or run_at)
        conclusion = conclusion if conclusion in (
            "success", "failure", "cancelled", "timed_out", "action_required", "skipped") else None
    except (ValueError, AttributeError, TypeError):
        latest, conclusion = None, None
    fallback = empty(last_run_at=latest, conclusion=conclusion)
    if not path or not Path(path).is_file():
        return fallback
    try:
        p = Path(path)
        if p.stat().st_size > 2_000_000:
            raise ValueError("oversized summary")
        data = json.loads(p.read_text(encoding="utf-8"))
        if data.get("schema") != 1 or data["execution"] not in EXECUTIONS:
            raise ValueError("unknown schema")
        execution = data["execution"]
        out = empty(execution, latest, conclusion)
        out["summary_run_at"] = timestamp(run_at)
        if run_id:
            out["source_run_id"] = str(integer(int(run_id), 1, 10**18))
        if execution == "SKIPPED_NO_CACHE" and "research_key" not in data:
            return out
        if data.get("production_approved") is not False or data.get("leakage_audit") != "PASS":
            raise ValueError("not approved research schema")
        state = data["state"]
        batch = integer(data["batch"], 1, 3)
        n = integer(data["n_hypotheses"], 50, 100)
        survivors = integer(data["n_survivors"], 0, n)
        if integer(state["completed_batches"], 1, 3) != batch:
            raise ValueError("batch mismatch")
        zero = integer(state["zero_streak"], 0, batch)
        exhausted = state["DATA_EXHAUSTED"]
        if type(exhausted) is not bool or exhausted != (zero >= 3) or state["status"] not in STATES:
            raise ValueError("state mismatch")
        if (state["status"] != ("DATA_EXHAUSTED" if exhausted else "REVIEW_REQUIRED" if batch == 3 else "BATCH_COMPLETE")
                or (zero > 0) != (survivors == 0)):
            raise ValueError("inconsistent state")
        rows = data["results"]
        if not isinstance(rows, list) or len(rows) != n:
            raise ValueError("hypothesis count mismatch")
        selected = []
        keys = set()
        for r in rows:
            h = r["hypothesis"]
            f, t, rule = h["filter"], numeric(h["threshold"]), h["rule"]
            if f not in FILTERS or rule not in RULES or t > 1 or (f,t,rule) in keys:
                raise ValueError("invalid hypothesis")
            keys.add((f,t,rule))
            if r["verdict"] not in ("SURVIVOR", "KILLED"):
                raise ValueError("invalid verdict")
            if r["verdict"] == "SURVIVOR":
                ci = r["ci95"]
                if not isinstance(ci, list) or len(ci) != 2:
                    raise ValueError("invalid CI")
                selected.append({"filter": f, "threshold": t, "rule": rule,
                                 "n": integer(r["n"], 100, 10**8),
                                 "roi": numeric(r["roi"]),
                                 "trimmed_roi": numeric(r["trimmed_roi"]),
                                 "ci95_lower": numeric(ci[0])})
        if len(selected) != survivors:
            raise ValueError("survivor count mismatch")
        out.update(state=state["status"], batch=batch, n_hypotheses=n,
                   n_killed=n-survivors, n_survivors=survivors, survivors=selected,
                   data_exhausted=exhausted, zero_streak=zero)
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return empty("INVALID_SUMMARY", latest, conclusion)


def from_environment():
    return read_alpha_summary(os.getenv("ALPHA_SUMMARY_PATH"), os.getenv("ALPHA_RUN_AT"),
                              os.getenv("ALPHA_RUN_ID"), os.getenv("ALPHA_LAST_RUN_AT"),
                              os.getenv("ALPHA_LAST_CONCLUSION"))


def attach(dashboard):
    """After existing deploy fallback/validation; preserve every existing field."""
    p = Path(dashboard)
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("invalid dashboard")
    data["alpha_factory"] = from_environment()
    build_status = os.getenv("ALPHA_BUILD_STATUS")
    if build_status in {"queued", "in_progress", "success", "failure", "cancelled", "timed_out", "action_required"}:
        data["alpha_factory"]["build_status"] = build_status
    tmp = p.with_name(p.name+".alpha.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    os.replace(tmp, p)


def selftest():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)/"summary.json"
        assert read_alpha_summary(p)["execution"] == "UNAVAILABLE"
        p.write_text('{"schema":1,"execution":"SKIPPED_NO_CACHE"}')
        assert read_alpha_summary(p)["n_hypotheses"] is None
        rows = [{"hypothesis":{"filter":"all","rule":"all","threshold":i/100},
                 "verdict":"KILLED"} for i in range(50)]
        row = rows[0]
        row.update(verdict="SURVIVOR", n=120, roi=1.4, trimmed_roi=1.2, ci95=[1.1,1.7])
        data = {"schema":1,"execution":"COMPLETE","research_key":"fixture",
                "production_approved":False,"leakage_audit":"PASS","batch":1,
                "n_hypotheses":50,"n_survivors":1,"results":rows,
                "state":{"completed_batches":1,"zero_streak":0,
                         "DATA_EXHAUSTED":False,"status":"BATCH_COMPLETE"}}
        p.write_text(json.dumps(data))
        result = read_alpha_summary(p,"2026-12-01T01:00:00Z",123)
        assert result["n_killed"] == 49 and result["survivors"][0]["n"] == 120
        assert result["source_run_id"] == "123"
        data["state"] = {"completed_batches":3,"zero_streak":3,"DATA_EXHAUSTED":True,
                         "status":"DATA_EXHAUSTED"}
        data.update(batch=3,n_survivors=0)
        row["verdict"] = "KILLED"
        p.write_text(json.dumps(data))
        assert read_alpha_summary(p)["data_exhausted"] is True
        data["n_survivors"] = 2
        p.write_text(json.dumps(data))
        assert read_alpha_summary(p)["execution"] == "INVALID_SUMMARY"
        dashboard = Path(d)/"dashboard.json"
        dashboard.write_text('{"hud":{"x":1}}')
        attach(dashboard)
        assert json.loads(dashboard.read_text())["hud"] == {"x":1}
        print("monitor_summary selftest PASS")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--dashboard")
    a = p.parse_args()
    if a.selftest:
        selftest()
    elif a.dashboard:
        attach(a.dashboard)
    else:
        p.error("provide --selftest or --dashboard")
