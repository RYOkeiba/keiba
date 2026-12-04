"""Internal, descriptive incremental-value log for a pre-registered shadow ablation.

No outcome changes, publication, requests, state mutation, or selection.
Upstream must independently verify all GitHub and official source attestations.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import math
import statistics
from pathlib import Path
import sys

from generation_summary import (
    SHA1, SHA256, TOKEN, canonical, integer, losses, matches, need, read_pinned, sha256, stamp,
)

KINDS = ("venue", "distance", "condition")
UPSTREAM_GAPS = frozenset({
    "missing_pregame_features", "missing_pregame_scores", "missing_official_result",
    "official_result_ambiguous", "insufficient_prestart_field", "not_selected_upstream",
})


def prepare_policy(policy):
    policy_id, stream, model, feature, protocol = (
        policy[key] for key in ("policy_id", "stream_id", "model_id", "feature_id", "protocol_id")
    )
    need(matches(policy_id, TOKEN) and stream in ("JRA", "LOCAL") and
         matches(model, TOKEN) and matches(feature, TOKEN) and matches(protocol, TOKEN) and matches(policy.get("registration_commit"), SHA1),
         "pre-registered ablation policy is required")
    registered = stamp(policy["registered_at"])
    ends = stamp(policy["end_at"])
    need(registered < ends, "invalid evaluation window")
    dimensions = policy["dimensions"]
    need(set(dimensions) == set(KINDS), "all cohort dimensions must be declared")
    thresholds, buckets = {}, {}
    for name in KINDS:
        decl = dimensions[name]
        threshold = decl["minimum_scored"]
        need(integer(threshold) and threshold > 0, "minimums must be explicitly set in policy")
        thresholds[name] = threshold
        configured = decl["cohorts"]
        need(isinstance(configured, list) and configured and len(configured) <= 150, "invalid cohort declaration")
        if name == "distance":
            ordered = []
            for band in configured:
                lo, hi = band["minimum_m"], band["maximum_m"]
                key = band["id"]
                need(integer(lo) and integer(hi) and 0 < lo <= hi and matches(key, TOKEN),
                     "invalid distance band")
                ordered.append((lo, hi, key))
            ordered.sort()
            need(len({k for _, _, k in ordered}) == len(ordered) and
                 all(a[1] < b[0] for a, b in zip(ordered, ordered[1:])), "overlapping or duplicate distance bands")
            buckets[name] = ordered
        else:
            need(all(matches(k, TOKEN) for k in configured) and len(set(configured)) == len(configured),
                 "invalid or duplicate declared cohort")
            buckets[name] = sorted(configured)
    return (policy_id, stream, model, feature, protocol, registered, ends, thresholds, buckets)


def memberships(race, buckets):
    dist = race.get("distance_m")
    return {
        "venue": race.get("venue_code") if race.get("venue_code") in buckets["venue"] else None,
        "distance": next((k for a, b, k in buckets["distance"] if a <= dist <= b), None)
                    if integer(dist) else None,
        "condition": race.get("condition_code") if race.get("condition_code") in buckets["condition"] else None,
    }


def immutable_digest(row, policy_id, stream, model, feature, protocol):
    payload = {key: row[key] for key in ("race_id", "post_time", "venue_code", "distance_m",
               "condition_code", "feature_manifest_sha256", "full_input_sha256", "ablated_input_sha256",
               "full_scores", "without_feature_scores")}
    payload.update(policy_id=policy_id, stream_id=stream, model_id=model, feature_id=feature, protocol_id=protocol)
    return sha256(canonical(payload).encode())


def pair(row, ids, registered, ends):
    post = stamp(row["post_time"])
    if not registered < post <= ends:
        return "outside_preregistered_window", None
    if row.get("upstream_gap") is not None:
        reason = row["upstream_gap"]
        need(isinstance(reason, str) and reason in UPSTREAM_GAPS, "invalid upstream gap reason")
        return reason, None
    locked = stamp(row["locked_at"])
    result = stamp(row["result_at"])
    if not registered < locked < post < result:
        return "unverified_timing", None
    if not (matches(row.get("lock_commit"), SHA1) and matches(row.get("official_result_commit"), SHA1) and
            row["lock_commit"] != row["official_result_commit"] and
            matches(row.get("feature_manifest_sha256"), SHA256) and
            matches(row.get("full_input_sha256"), SHA256) and matches(row.get("ablated_input_sha256"), SHA256) and
            row["full_input_sha256"] != row["ablated_input_sha256"] and
            row.get("forecast_sha256") == immutable_digest(row, *ids)):
        return "unverified_pair_evidence", None
    full, ablated = losses(row["without_feature_scores"], row["full_scores"], row["winner"])
    return None, (full, ablated, ablated - full)


def describe(rows, total, minimum):
    n = len(rows)
    averages = tuple(statistics.mean(p[i] for p in rows) for i in range(3)) if rows else (None,) * 3
    return {
        "n_expected": total, "n_scored": n, "n_unscored": total - n, "minimum_scored": minimum,
        "coverage": "minimum_met" if minimum is not None and n >= minimum else (
            "below_minimum" if minimum is not None else "unclassified"),
        "mean_full_log_loss": averages[0], "mean_ablated_log_loss": averages[1],
        "mean_incremental_value": averages[2],
        "recommendation": None,  # Admission and inference are intentionally not configured.
    }


def assess(envelope):
    need(envelope.get("schema") == 1, "unsupported envelope")
    policy = envelope["policy"]
    policy_id, stream, model, feature, protocol, registered, ends, thresholds, buckets = prepare_policy(policy)
    ids = policy_id, stream, model, feature, protocol
    source = envelope["rows"]
    need(isinstance(source, list) and len(source) <= 100_000, "invalid race list")
    seen = set()
    grouped = defaultdict(list)
    total = defaultdict(int)
    # Always include declared groups so zero-coverage gaps stay visible.
    for kind in KINDS:
        for cohort in ([band[2] for band in buckets[kind]] if kind == "distance" else buckets[kind]):
            total[(kind, cohort)] = 0
    audit, all_scores = [], []
    for row in source:
        race_id = row["race_id"]
        need(matches(race_id, TOKEN) and race_id not in seen and row.get("stream_id") == stream,
             "invalid identity, mixed streams, or duplicate race")
        seen.add(race_id)
        cohorts = memberships(row, buckets)
        try:
            reason, score = pair(row, ids, registered, ends)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            reason, score = ("incomplete_pair_fields" if isinstance(exc, KeyError) else "invalid_pair"), None
        if score is not None and not all(math.isfinite(x) for x in score):
            reason, score = "invalid_pair", None
        if score is not None:
            all_scores.append(score)
        for kind, cohort in cohorts.items():
            key = kind, cohort
            total[key] += 1
            if score is not None:
                grouped[key].append(score)
        audit.append({"race_id": race_id, "status": "scored" if score is not None else "unscored",
                      "reason": reason, "cohorts": cohorts, "incremental_value": score[2] if score is not None else None})
    summary = []
    for kind, cohort in sorted(total, key=lambda k: (k[0], k[1] is None, k[1] or "")):
        row = describe(grouped[(kind, cohort)], total[(kind, cohort)], thresholds[kind] if cohort else None)
        summary.append({"dimension": kind, "cohort_id": cohort, **row})
    return {
        "schema": 1, "policy_id": policy_id, "stream_id": stream, "model_id": model, "feature_id": feature,
        "scope": "internal_shadow_descriptive_only", "production_promotion": False, "protocol_id": protocol,
        "sign": "ablated_minus_full_positive_favors_feature",
        "recommendation": None, "decision_status": "admission_and_inference_not_registered",
        "n_expected": len(source), "n_scored": len(all_scores), "n_unscored": len(source) - len(all_scores),
        "cohorts": summary, "race_audit": sorted(audit, key=lambda row: row["race_id"]),
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--envelope", required=True, type=Path)
    p.add_argument("--expected-sha256", required=True)
    args = p.parse_args(argv)
    try:
        result = assess(read_pinned(args.envelope, args.expected_sha256))
        print(canonical(result))
    except (ValueError, TypeError, KeyError, OSError, OverflowError) as exc:
        print(f"shadow ablation refused ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
