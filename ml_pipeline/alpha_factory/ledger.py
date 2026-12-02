"""Durable experiment ledger for the Alpha Factory.

The ledger is an append-only JSONL file kept in the repository
(``experiments.jsonl`` next to this module).  It replaces the previous
practice of carrying research state only in a 90-day CI artifact: every
hypothesis family -- preregistered, killed, failed or surviving -- gets one
record with its rationale, data period/version, code SHA, fixed evaluation
criteria, budget, result, rejection reason and next decision, so work can
be resumed from GitHub alone.

Rules enforced here (evaluation code decides, never commentary):
- A hypothesis_id is immutable: re-registering the same id with different
  signature, data version or evaluation criteria is rejected.  Changed
  conditions after seeing results require a NEW hypothesis_id
  (``parent_hypothesis_id`` links the lineage).
- Terminal records (killed / failed / rejected / final_fail) must carry a
  rejection_reason or a result; survivor / final_pass records must carry a
  result.
- Duplicate signatures (same filters x rules x thresholds) are rejected
  unless they belong to the same hypothesis_id.

Synthetic selftest only; no data or network access.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
from pathlib import Path

SCHEMA = 1
ID_PATTERN = re.compile(r"^AF-[A-Z0-9][A-Z0-9\-]*$")
STATUSES = {
    "proposed",        # Issue draft only; not yet accepted for exploration
    "preregistered",   # accepted, criteria frozen, not yet run
    "exploring",       # exploration batch running / partially done
    "killed",          # exploration gates failed (rejected on evidence)
    "failed",          # execution error; no verdict on the hypothesis
    "survivor",        # passed exploration gates; NOT production approved
    "final_preregistered",  # frozen for final validation on future data
    "final_pass",      # passed final validation; promotion candidate only
    "final_fail",      # failed final validation
    "rejected",        # rejected at proposal review without running
}
TERMINAL_REASON_REQUIRED = {"killed", "failed", "final_fail", "rejected"}
RESULT_REQUIRED = {"survivor", "final_pass"}

# The fixed exploration criteria of the existing batch (guillotine.py).
# Proposals and final validations must reference these exact gates to stay
# comparable with the fixed batch at the same budget.
STANDARD_EVALUATION = {
    "primary_metric": "gross_roi",
    "min_bets": 100,
    "min_races": 30,
    "trimmed_roi_gt": 1.0,
    "ci95_lower_gt": 1.0,
    "multiplicity": "holm",
    "alpha": 0.05 / 3,
    "bootstraps": 4999,
    "trim_top_fraction": 0.01,
}
STANDARD_BUDGET = {"n_candidates": 72, "max_bootstraps": 4999}


class LedgerError(ValueError):
    pass


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False,
                      allow_nan=False, separators=(",", ":")).encode("utf-8")


def signature_of(record) -> str:
    sig = record.get("signature") or {}
    return hashlib.sha256(canonical({
        "filters": sorted(sig.get("filters", [])),
        "rules": sorted(sig.get("rules", [])),
        "thresholds": sorted(float(t) for t in sig.get("thresholds", [])),
        # 候補段階の記録は filters/rules が空でも区別できるよう、候補IDと説明文も署名に含める。
        "candidate": sig.get("candidate", ""),
        "text": sig.get("text", ""),
    })).hexdigest()


def _require(condition, message):
    if not condition:
        raise LedgerError(message)


def validate_record(record, existing=()):
    _require(isinstance(record, dict), "record must be an object")
    _require(record.get("schema") == SCHEMA, "schema must be 1")
    hid = record.get("hypothesis_id", "")
    _require(ID_PATTERN.match(hid or ""), f"invalid hypothesis_id: {hid!r}")
    _require(record.get("status") in STATUSES,
             f"invalid status: {record.get('status')!r}")
    _require(bool(str(record.get("rationale", "")).strip()),
             "rationale is required")
    _require(isinstance(record.get("basis"), list), "basis must be a list")
    data = record.get("data") or {}
    stage = record.get("stage", "evaluable")
    _require(stage in ("evaluable", "candidate"), f"invalid stage: {stage!r}")
    if stage == "candidate":
        # 候補段階: 実装もデータ期間も未定でよい。出典は必須、期間は与えられた場合のみ順序を検査する。
        _require(bool(str(record.get("source", "")).strip()),
                 "candidate stage requires source")
        if data.get("period_start") or data.get("period_end"):
            _require(bool(data.get("period_start") and data.get("period_end")),
                     "candidate data period must be complete or absent")
            _require(data["period_start"] <= data["period_end"],
                     "data period is inverted")
    else:
        for field in ("period_start", "period_end", "cutoff", "data_version"):
            _require(bool(data.get(field)), f"data.{field} is required")
        _require(data["period_start"] <= data["period_end"],
                 "data period is inverted")
        _require(bool(record.get("code_sha")), "code_sha is required")
    evaluation = record.get("evaluation") or {}
    _require(evaluation.get("primary_metric"),
             "evaluation.primary_metric is required")
    _require(evaluation.get("multiplicity") in ("holm", "none-single-candidate"),
             "evaluation.multiplicity must declare the multiple-candidate rule")
    budget = record.get("budget") or {}
    _require(isinstance(budget.get("n_candidates"), int)
             and budget["n_candidates"] > 0,
             "budget.n_candidates must be a positive integer")
    _require(bool(str(record.get("next_decision", "")).strip()),
             "next_decision is required")
    status = record["status"]
    if status in TERMINAL_REASON_REQUIRED:
        _require(bool(record.get("rejection_reason")) or record.get("result"),
                 f"status {status} requires rejection_reason or result")
    if status in RESULT_REQUIRED:
        _require(isinstance(record.get("result"), dict),
                 f"status {status} requires a result object")
    sig = signature_of(record)
    for other in existing:
        if other.get("hypothesis_id") == hid:
            _require(signature_of(other) == sig,
                     "same hypothesis_id with a different signature: "
                     "changed conditions require a new hypothesis_id")
            _require(other.get("evaluation") == evaluation,
                     "same hypothesis_id with different evaluation criteria: "
                     "changed conditions require a new hypothesis_id")
            _require(other.get("data", {}).get("data_version")
                     == data.get("data_version"),
                     "same hypothesis_id with a different data version: "
                     "changed conditions require a new hypothesis_id")
        elif signature_of(other) == sig and record.get("signature"):
            raise LedgerError(
                f"duplicate signature already held by "
                f"{other.get('hypothesis_id')}")
    return record


def load(path):
    path = Path(path)
    if not path.exists():
        return []
    records = []
    for line in path.read_text().splitlines():
        if line.strip():
            record = json.loads(line)
            validate_record(record, records)
            records.append(record)
    return records


def append(path, record):
    """Validate and append one record; the file is never rewritten."""
    records = load(path)
    validate_record(record, records)
    with Path(path).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return record


def summarize(records):
    by_status = {}
    for r in records:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    return {"n_records": len(records), "by_status": by_status,
            "hypothesis_ids": [r["hypothesis_id"] for r in records],
            "signatures": {r["hypothesis_id"]: signature_of(r)
                           for r in records}}


def _sample(hid="AF-TEST-001", **overrides):
    record = {
        "schema": SCHEMA, "hypothesis_id": hid, "status": "preregistered",
        "created_at": "2026-12-01", "rationale": "synthetic rationale",
        "basis": ["synthetic"], "parent_hypothesis_id": None,
        "signature": {"filters": ["all"], "rules": ["top1"],
                      "thresholds": [0.13, 0.14]},
        "data": {"period_start": "2023-01-01", "period_end": "2025-09-30",
                 "cutoff": "2025-10-01", "data_version": "synthetic-v1",
                 "snapshot_sha256": "0" * 64},
        "code_sha": "synthetic", "evaluation": dict(STANDARD_EVALUATION),
        "budget": dict(STANDARD_BUDGET), "result": None,
        "rejection_reason": None,
        "next_decision": "run exploration batch",
    }
    record.update(overrides)
    return record


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "experiments.jsonl"
        append(path, _sample())
        # Killed hypotheses stay in the ledger with their reason.
        append(path, _sample("AF-TEST-002", status="killed",
                             signature={"filters": ["turf"], "rules": ["all"],
                                        "thresholds": [0.2]},
                             rejection_reason="no candidate passed gates",
                             next_decision="do not re-run this signature"))
        records = load(path)
        assert summarize(records)["by_status"] == {
            "preregistered": 1, "killed": 1}
        # Duplicate signature under a new id is rejected.
        try:
            append(path, _sample("AF-TEST-003"))
        except LedgerError:
            pass
        else:
            raise AssertionError("duplicate signature accepted")
        # Same id, changed evaluation -> must use a new hypothesis_id.
        changed = _sample()
        changed["evaluation"] = dict(STANDARD_EVALUATION, min_bets=50)
        try:
            append(path, changed)
        except LedgerError:
            pass
        else:
            raise AssertionError("changed criteria under same id accepted")
        # Terminal status without a reason is rejected.
        try:
            append(path, _sample("AF-TEST-004", status="killed",
                                 signature={"filters": ["dirt"],
                                            "rules": ["all"],
                                            "thresholds": [0.3]}))
        except LedgerError:
            pass
        else:
            raise AssertionError("killed record without reason accepted")
    # 候補段階（stage=candidate）の検査: 出典必須、期間なしは可、期間の不整合は不可、評価段階は従来どおり。
    cand = _sample("AF-CAND-001", stage="candidate", source="synthetic-source",
                   data={"period_start": "", "period_end": "", "cutoff": "",
                         "data_version": "", "snapshot_sha256": ""}, code_sha="none-yet")
    validate_record(cand)
    for bad, msg in [
        (dict(cand, source=""), "source"),
        (dict(cand, data={"period_start": "2025-01-01", "period_end": "2024-01-01"}), "inverted"),
        (_sample("AF-EVAL-001", data={"period_start": "", "period_end": "2025-09-30",
                                     "cutoff": "2025-10-01", "data_version": "v"}), "period_start"),
        (dict(cand, stage="unknown"), "invalid stage"),
    ]:
        try:
            validate_record(bad)
        except LedgerError as e:
            assert msg in str(e), f"wrong error for {msg}: {e}"
        else:
            raise AssertionError(f"accepted invalid candidate/evaluable record: {msg}")
    # 署名の衝突: filters/rules が空でも、候補ID・説明が違えば別の署名になる。
    a = _sample("AF-SIG-A", signature={"candidate": "AF-SIG-A", "text": "alpha"})
    b = _sample("AF-SIG-B", signature={"candidate": "AF-SIG-B", "text": "beta"})
    assert signature_of(a) != signature_of(b), "空の署名同士が衝突した"
    validate_record(b, [a])
    print("ledger selftest PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--ledger")
    parser.add_argument("--check", action="store_true",
                        help="validate the ledger file and print a summary")
    args = parser.parse_args()
    if args.selftest:
        selftest()
    elif args.ledger and args.check:
        print(json.dumps(summarize(load(args.ledger)),
                         ensure_ascii=False, indent=2))
    else:
        parser.error("provide --selftest or --ledger PATH --check")
