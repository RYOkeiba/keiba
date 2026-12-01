"""Proposal-only hypothesis generation for the Alpha Factory.

Reads the experiment ledger plus the fixed batch config and validates
AI-authored candidate proposals BEFORE anything is run:

- the proposal must state its rationale, how it differs from every
  existing family, and a falsification condition;
- its signature must not duplicate the fixed batches or any ledger record
  (threshold overlap with a preregistered batch is a duplicate);
- its budget must not exceed the fixed batch budget (72 candidates,
  4999 bootstraps) and its evaluation must equal the standard gates, so a
  proposal is always comparable with the fixed batch at the same budget;
- the output is an Issue *draft* (markdown).  Nothing is executed, no
  Issue is created and no batch is activated by this module: a human
  reviews the draft, and only then is the hypothesis registered in the
  ledger and staged through the existing alpha-change Issue flow.

``suggest_next`` is a deterministic, ledger-driven starting point for an
AI draft: it proposes the first threshold sextet disjoint from every
existing batch, with the standard filters/rules.  Its rationale and
falsification condition are templates grounded in the ledger state and
must be sharpened by the reviewer before acceptance.

Synthetic selftest only; no data or network access.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path

from .ledger import (LedgerError, STANDARD_BUDGET, STANDARD_EVALUATION,
                     load, signature_of)

MAX_CANDIDATES = STANDARD_BUDGET["n_candidates"]      # 72 = one fixed batch
MAX_BOOTSTRAPS = STANDARD_BUDGET["max_bootstraps"]    # 4999


def _require(condition, message):
    if not condition:
        raise LedgerError(message)


def existing_thresholds(config, records):
    used = {float(t) for batch in config["threshold_batches"] for t in batch}
    for r in records:
        used.update(float(t)
                    for t in (r.get("signature") or {}).get("thresholds", []))
    return used


def validate_proposal(proposal, config, records):
    _require(bool(str(proposal.get("hypothesis_id", "")).strip()),
             "hypothesis_id is required")
    _require(all(r.get("hypothesis_id") != proposal["hypothesis_id"]
                 for r in records),
             "hypothesis_id already exists in the ledger")
    for field in ("rationale", "difference_from_existing",
                  "falsification_condition"):
        _require(bool(str(proposal.get(field, "")).strip()),
                 f"{field} is required")
    sig = proposal.get("signature") or {}
    _require(sorted(sig.get("filters", [])) == sorted(config["filters"]),
             "proposal must use the fixed batch filters for comparability")
    _require(sorted(sig.get("rules", [])) == sorted(config["rules"]),
             "proposal must use the fixed batch rules for comparability")
    thresholds = [float(t) for t in sig.get("thresholds", [])]
    _require(len(thresholds) == 6 and len(set(thresholds)) == 6,
             "a proposal batch is exactly six unique thresholds")
    _require(all(0 <= t <= 1 for t in thresholds),
             "thresholds must lie in [0, 1]")
    overlap = sorted(set(thresholds) & existing_thresholds(config, records))
    _require(not overlap,
             f"thresholds duplicate an existing family: {overlap}")
    budget = proposal.get("budget") or {}
    n = len(config["filters"]) * len(config["rules"]) * len(thresholds)
    _require(budget.get("n_candidates") == n == MAX_CANDIDATES,
             "proposal must match the fixed batch size (72 candidates) "
             "so it is comparable at the same budget")
    _require(budget.get("max_bootstraps", MAX_BOOTSTRAPS + 1) <= MAX_BOOTSTRAPS,
             "bootstrap budget exceeds the fixed batch budget")
    _require(proposal.get("evaluation") == STANDARD_EVALUATION,
             "evaluation must equal the standard gates; relaxing or "
             "changing criteria is a human decision and a new registration")
    fake = {"signature": sig}
    _require(all(signature_of(fake) != signature_of(r) for r in records
                 if r.get("signature")),
             "signature duplicates a ledger record")
    return proposal


def render_issue_draft(proposal):
    sig = proposal["signature"]
    return f"""# Alpha hypothesis proposal {proposal['hypothesis_id']} (DRAFT — proposal only, do not run)

## Rationale
{proposal['rationale']}

## Difference from existing families
{proposal['difference_from_existing']}

## Falsification condition
{proposal['falsification_condition']}

## Signature and budget (fixed-batch comparable)
- filters: {sig['filters']}
- rules: {sig['rules']}
- thresholds: {sig['thresholds']}
- candidates: {proposal['budget']['n_candidates']} (fixed batch = 72)
- max bootstraps: {proposal['budget']['max_bootstraps']} (fixed batch = 4999)
- evaluation: standard guillotine gates (Holm, min 100 bets / 30 races,
  trimmed ROI > 1, bootstrap CI95 lower > 1) — unchanged

## Review flow
1. Human reviews this draft (clarity of hypothesis, duplication, rationale).
2. If accepted: register status=preregistered in
   ml_pipeline/alpha_factory/experiments.jsonl, then stage the thresholds
   through the existing alpha-change Issue template for a review PR.
3. If rejected: register status=rejected with the reason. Do not delete.
"""


def suggest_next(config, records):
    """Deterministic next-candidate skeleton grounded in the ledger state."""
    used = existing_thresholds(config, records)
    start = 0.13
    while any(round(start + 0.01 * i, 2) in used for i in range(6)):
        start = round(start + 0.01, 2)
        _require(start <= 0.9, "no disjoint threshold sextet remains in range")
    thresholds = [round(start + 0.01 * i, 2) for i in range(6)]
    n_existing = len(records)
    return {
        "hypothesis_id": "AF-PROP-DRAFT",
        "rationale": (
            f"Fixed batches and {n_existing} ledger record(s) cover "
            f"thresholds up to {max(used) if used else 0}; the residual "
            f"threshold region starting at {thresholds[0]} is unexplored "
            "under the same filters/rules, so the same frozen baseline can "
            "be screened there without re-testing any existing family."),
        "difference_from_existing": (
            f"Thresholds {thresholds} are disjoint from every fixed batch "
            "and every ledger signature; filters, rules, model, gates and "
            "budget are identical to the fixed batch."),
        "falsification_condition": (
            "Killed if no candidate in this batch passes all standard "
            "guillotine gates on exploration data (Holm-adjusted p <= "
            "0.05/3, >=100 bets, >=30 race clusters, trimmed ROI > 1, "
            "CI95 lower > 1); early stopping applies to exploration only."),
        "signature": {"filters": list(config["filters"]),
                      "rules": list(config["rules"]),
                      "thresholds": thresholds},
        "budget": dict(STANDARD_BUDGET),
        "evaluation": dict(STANDARD_EVALUATION),
    }


def selftest():
    config = {"filters": ["all", "turf", "dirt", "graded"],
              "rules": ["all", "top1", "top2"],
              "threshold_batches": [[0, .01, .02, .03, .04, .05],
                                    [.005, .015, .025, .035, .045, .055],
                                    [.06, .07, .08, .09, .1, .12]]}
    proposal = suggest_next(config, [])
    assert proposal["signature"]["thresholds"] == [.13, .14, .15, .16, .17, .18]
    validate_proposal(proposal, config, [])
    draft = render_issue_draft(proposal)
    assert "Falsification condition" in draft and "do not run" in draft
    # Overlapping thresholds are duplicates.
    bad = dict(proposal, hypothesis_id="AF-PROP-BAD",
               signature=dict(proposal["signature"],
                              thresholds=[.12, .2, .21, .22, .23, .24]))
    try:
        validate_proposal(bad, config, [])
    except LedgerError:
        pass
    else:
        raise AssertionError("overlapping proposal accepted")
    # Over-budget proposals are rejected.
    bad2 = dict(proposal, hypothesis_id="AF-PROP-BAD2",
                budget={"n_candidates": 144, "max_bootstraps": 4999})
    try:
        validate_proposal(bad2, config, [])
    except LedgerError:
        pass
    else:
        raise AssertionError("over-budget proposal accepted")
    # Relaxed evaluation criteria are rejected (human decision, new id).
    bad3 = dict(proposal, hypothesis_id="AF-PROP-BAD3",
                evaluation=dict(STANDARD_EVALUATION, min_bets=10))
    try:
        validate_proposal(bad3, config, [])
    except LedgerError:
        pass
    else:
        raise AssertionError("relaxed-criteria proposal accepted")
    print("propose selftest PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--config")
    parser.add_argument("--ledger")
    parser.add_argument("--suggest", action="store_true",
                        help="print the next proposal draft (proposal only)")
    args = parser.parse_args()
    if args.selftest:
        selftest()
    elif args.suggest and args.config:
        config = json.loads(Path(args.config).read_text())
        records = load(args.ledger) if args.ledger else []
        proposal = validate_proposal(suggest_next(config, records),
                                      config, records)
        print(render_issue_draft(proposal))
    else:
        parser.error("provide --selftest or --config PATH --suggest")
