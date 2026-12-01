"""Final validation on future data, preregistered and frozen.

Exploration (batch_runner/guillotine) may use early stopping and adaptive
screening.  Final validation may not: before any final-period data is
touched, the hypothesis, primary metric, gates, end condition and the
multiple-candidate rule are frozen into a preregistration whose SHA-256 is
recorded in the ledger.  This module enforces, in code:

- the preregistration hash still matches the record being validated
  (any change to metric / gates / candidate set after seeing results is
  rejected -- such a change requires a new hypothesis_id in the ledger);
- the validation period starts at or after the preregistered final-period
  start and does not overlap the exploration period or its cutoff;
- every preregistered candidate is adjudicated together, with Holm
  correction across the whole candidate set (no cherry-picking);
- the verdict comes only from the evaluation gates.  A final pass yields
  ``production_approved=False``: promotion still needs a human-reviewed PR
  with rationale and reproduction steps (see LEDGER.md).

Synthetic selftest only; no data or network access.
"""
from __future__ import annotations
import argparse
import hashlib
import json

from .guillotine import holm
from .ledger import LedgerError, canonical, validate_record


def _require(condition, message):
    if not condition:
        raise LedgerError(message)


def preregister(record, candidate_ids, final_period_start, final_period_end,
                end_condition):
    """Freeze a survivor for final validation; returns the prereg dict."""
    _require(record.get("status") in ("survivor", "final_preregistered"),
             "only an exploration survivor can enter final validation")
    _require(isinstance(record.get("result"), dict),
             "exploration result must be recorded before final validation")
    candidate_ids = list(candidate_ids)
    _require(bool(candidate_ids) and len(set(candidate_ids)) == len(candidate_ids),
             "candidate_ids must be non-empty and unique")
    _require(final_period_start > record["data"]["period_end"],
             "final period must start after the exploration period ends")
    _require(final_period_start >= record["data"]["cutoff"],
             "final period must not precede the exploration cutoff")
    _require(final_period_start <= final_period_end,
             "final period is inverted")
    _require(bool(str(end_condition).strip()), "end_condition is required")
    prereg = {
        "hypothesis_id": record["hypothesis_id"],
        "candidate_ids": candidate_ids,
        "evaluation": record["evaluation"],
        "exploration_data_version": record["data"]["data_version"],
        "final_period_start": final_period_start,
        "final_period_end": final_period_end,
        "end_condition": end_condition,
        "multiplicity": record["evaluation"]["multiplicity"],
        "production_approved": False,
    }
    prereg["prereg_sha256"] = hashlib.sha256(canonical(prereg)).hexdigest()
    return prereg


def verify_preregistration(prereg, record):
    body = {k: v for k, v in prereg.items() if k != "prereg_sha256"}
    _require(hashlib.sha256(canonical(body)).hexdigest()
             == prereg.get("prereg_sha256"),
             "preregistration hash mismatch: conditions were changed after "
             "freezing; register a new hypothesis_id instead")
    _require(prereg["hypothesis_id"] == record["hypothesis_id"],
             "preregistration belongs to a different hypothesis")
    _require(prereg["evaluation"] == record["evaluation"],
             "evaluation criteria differ from the preregistration: "
             "changed conditions require a new hypothesis_id")
    _require(prereg["exploration_data_version"]
             == record["data"]["data_version"],
             "data version differs from the preregistration")
    return True


def adjudicate_final(prereg, record, results, used_period_start,
                     used_period_end):
    """Decide pass/fail for ALL preregistered candidates at once.

    ``results`` maps candidate_id -> guillotine.metrics-style dict with
    n, n_races, trimmed_roi, ci95 and p.  Missing candidates fail closed.
    """
    verify_preregistration(prereg, record)
    _require(used_period_start >= prereg["final_period_start"],
             "validation used data before the preregistered final period")
    _require(used_period_end <= prereg["final_period_end"],
             "validation used data after the preregistered final period")
    _require(used_period_start > record["data"]["period_end"],
             "validation period overlaps the exploration period")
    ev = prereg["evaluation"]
    ids = prereg["candidate_ids"]
    _require(set(results) == set(ids),
             "results must cover exactly the preregistered candidates")
    rows = [results[i] for i in ids]
    if ev["multiplicity"] == "holm":
        adjusted = holm([r["p"] for r in rows])
    else:
        _require(len(ids) == 1, "multiplicity 'none' requires one candidate")
        adjusted = [r["p"] for r in rows]
    verdicts = {}
    for cid, row, p_adj in zip(ids, rows, adjusted):
        gates = {
            "min_bets": row["n"] >= ev["min_bets"],
            "min_races": row["n_races"] >= ev["min_races"],
            "trimmed_roi": row["trimmed_roi"] is not None
                           and row["trimmed_roi"] > ev["trimmed_roi_gt"],
            "ci_lower": row["ci95"] is not None
                        and row["ci95"][0] > ev["ci95_lower_gt"],
            "multiplicity": p_adj <= ev["alpha"],
        }
        verdicts[cid] = {"gates": gates, "p_adjusted": p_adj,
                         "verdict": "FINAL_PASS" if all(gates.values())
                                    else "FINAL_FAIL"}
    return {"hypothesis_id": prereg["hypothesis_id"],
            "verdicts": verdicts,
            "any_final_pass": any(v["verdict"] == "FINAL_PASS"
                                  for v in verdicts.values()),
            "production_approved": False,
            "next_step": "human-reviewed promotion PR (see LEDGER.md)"}


def selftest():
    from .ledger import STANDARD_EVALUATION, _sample
    record = _sample("AF-TEST-FINAL-001", status="survivor",
                     result={"n_survivors": 1})
    validate_record(record)
    prereg = preregister(record, ["c1", "c2"], "2025-10-01", "2026-03-31",
                          "all races in the final period settled")
    good = {"n": 150, "n_races": 40, "trimmed_roi": 1.2,
            "ci95": [1.05, 1.4], "p": 0.001}
    bad = {"n": 150, "n_races": 40, "trimmed_roi": 0.9,
           "ci95": [0.7, 1.1], "p": 0.4}
    out = adjudicate_final(prereg, record, {"c1": good, "c2": bad},
                           "2025-10-01", "2026-03-31")
    assert out["verdicts"]["c1"]["verdict"] == "FINAL_PASS"
    assert out["verdicts"]["c2"]["verdict"] == "FINAL_FAIL"
    assert out["production_approved"] is False
    # Tampering with the frozen metric after seeing results is rejected.
    tampered = dict(prereg, evaluation=dict(STANDARD_EVALUATION,
                                            min_bets=10))
    try:
        adjudicate_final(tampered, record, {"c1": good, "c2": bad},
                         "2025-10-01", "2026-03-31")
    except LedgerError:
        pass
    else:
        raise AssertionError("tampered preregistration accepted")
    # Reusing exploration-period data for final validation is rejected.
    try:
        adjudicate_final(prereg, record, {"c1": good, "c2": bad},
                         "2025-09-01", "2026-03-31")
    except LedgerError:
        pass
    else:
        raise AssertionError("exploration-period reuse accepted")
    # Dropping a losing candidate from the results is rejected.
    try:
        adjudicate_final(prereg, record, {"c1": good},
                         "2025-10-01", "2026-03-31")
    except LedgerError:
        pass
    else:
        raise AssertionError("partial candidate set accepted")
    # A non-survivor cannot enter final validation.
    try:
        preregister(_sample("AF-TEST-FINAL-002"), ["c1"],
                    "2025-10-01", "2026-03-31", "end")
    except LedgerError:
        pass
    else:
        raise AssertionError("non-survivor entered final validation")
    print("final_validation selftest PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true", required=True)
    parser.parse_args()
    selftest()
