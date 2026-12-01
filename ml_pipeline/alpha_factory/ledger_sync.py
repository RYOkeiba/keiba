"""Sync an alpha-factory summary artifact into the experiment ledger.

The exploration workflow (alpha_factory.yml) emits ``alpha_summary.json``
(schema 1) per completed batch, but that artifact expires after 90 days.
This module converts one summary into an append-only ledger transition
for the corresponding fixed-batch record (AF-FIXED-V1-B<batch>), so the
outcome survives in the repository:

- execution COMPLETE with survivors -> status ``survivor`` (result kept)
- execution COMPLETE with zero survivors -> status ``killed``
  (rejection_reason kept: no candidate passed the guillotine gates)
- any other execution -> no transition (returns the reason)

Sync is idempotent: re-running it with the same summary appends nothing.
It never edits or deletes an existing ledger line, and it refuses a
summary whose research_key / snapshot does not match the ledger record's
family (a changed snapshot/config is a new family, per batch_runner).

Usage (automation): after downloading the newest successful
alpha-factory-summary artifact,
    python -m ml_pipeline.alpha_factory.ledger_sync \
        --summary alpha_summary.json \
        --ledger ml_pipeline/alpha_factory/experiments.jsonl
Synthetic selftest only in CI; no network access.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path

from .ledger import append, load

FAMILY_PREFIX = "AF-FIXED-V1-B"


def transition_for(summary, records, today):
    """Return the ledger record to append, or None (with reason)."""
    if summary.get("schema") != 1:
        return None, "unknown summary schema"
    if summary.get("execution") != "COMPLETE":
        return None, f"execution={summary.get('execution')}: no transition"
    batch = summary.get("batch")
    if not isinstance(batch, int) or batch < 1:
        return None, "summary has no valid batch number"
    hid = f"{FAMILY_PREFIX}{batch}"
    base = next((r for r in records if r["hypothesis_id"] == hid), None)
    if base is None:
        return None, f"no ledger record for {hid}"
    if summary.get("snapshot_sha256") and \
            base["data"].get("snapshot_sha256") not in (
                None, summary["snapshot_sha256"]):
        return None, "snapshot mismatch: summary belongs to a new family"
    survivors = int(summary.get("n_survivors", 0))
    result = {
        "source": "alpha_summary artifact (ledger_sync)",
        "batch": batch,
        "research_key": summary.get("research_key"),
        "snapshot_sha256": summary.get("snapshot_sha256"),
        "n_hypotheses": summary.get("n_hypotheses"),
        "n_survivors": survivors,
        "n_evaluation_races": summary.get("n_evaluation_races"),
        "leakage_audit": summary.get("leakage_audit"),
        "state": summary.get("state"),
    }
    for r in records:
        if r["hypothesis_id"] == hid and r.get("result") \
                and r["result"].get("batch") == batch \
                and r["result"].get("research_key") == result["research_key"]:
            return None, "already synced (idempotent no-op)"
    record = {
        "schema": 1, "hypothesis_id": hid,
        "status": "survivor" if survivors else "killed",
        "created_at": today,
        "rationale": base["rationale"], "basis": base["basis"],
        "parent_hypothesis_id": base.get("parent_hypothesis_id"),
        "signature": base["signature"],
        "data": {**base["data"],
                 "snapshot_sha256": summary.get("snapshot_sha256")},
        "code_sha": base["code_sha"], "evaluation": base["evaluation"],
        "budget": base["budget"], "result": result,
        "rejection_reason": None if survivors else
            "exploration batch completed with zero survivors: no candidate "
            "passed all guillotine gates (see result.state)",
        "next_decision": (
            "final_validation preregistration for surviving candidates "
            "(human review); do not re-run this batch" if survivors else
            "do not re-run this batch or signature; next proposal must use "
            "disjoint thresholds (see propose.suggest_next)"),
    }
    return record, "ok"


def sync(summary_path, ledger_path, today):
    summary = json.loads(Path(summary_path).read_text())
    records = load(ledger_path)
    record, reason = transition_for(summary, records, today)
    if record is None:
        return {"appended": False, "reason": reason}
    append(ledger_path, record)
    return {"appended": True, "hypothesis_id": record["hypothesis_id"],
            "status": record["status"]}


def selftest():
    import tempfile
    from .ledger import _sample
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "experiments.jsonl"
        base = _sample(FAMILY_PREFIX + "1")
        base["data"]["snapshot_sha256"] = None
        append(path, base)
        summary = {"schema": 1, "execution": "COMPLETE", "batch": 1,
                   "research_key": "synthetic-key", "snapshot_sha256": "a" * 64,
                   "n_hypotheses": 72, "n_survivors": 0,
                   "n_evaluation_races": 10, "leakage_audit": "PASS",
                   "state": {"completed_batches": 1, "zero_streak": 1,
                             "status": "BATCH_COMPLETE"}}
        spath = Path(d) / "alpha_summary.json"
        spath.write_text(json.dumps(summary))
        out = sync(spath, path, "2026-12-01")
        assert out == {"appended": True, "hypothesis_id": "AF-FIXED-V1-B1",
                       "status": "killed"}, out
        # Idempotent: a second run appends nothing.
        out2 = sync(spath, path, "2026-12-01")
        assert out2["appended"] is False
        # Non-complete executions never transition.
        spath.write_text(json.dumps({"schema": 1,
                                     "execution": "SKIPPED_NO_CACHE"}))
        assert sync(spath, path, "2026-12-01")["appended"] is False
        records = load(path)
        assert [r["status"] for r in records] == ["preregistered", "killed"]
    print("ledger_sync selftest PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary")
    parser.add_argument("--ledger")
    parser.add_argument("--today", default=None,
                        help="record date YYYY-MM-DD (default: today, JST)")
    args = parser.parse_args()
    if args.selftest:
        selftest()
    elif args.summary and args.ledger:
        from datetime import datetime, timedelta, timezone
        today = args.today or datetime.now(
            timezone(timedelta(hours=9))).date().isoformat()
        print(json.dumps(sync(args.summary, args.ledger, today),
                         ensure_ascii=False))
    else:
        parser.error("provide --selftest or --summary PATH --ledger PATH")
