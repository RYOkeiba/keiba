"""Data-only public aggregate for the frozen Unit02 shadow policy.

The caller must supply the hash of an evidence envelope independently audited
and pinned by GitHub. This module cannot verify GitHub timestamps or official
results against an external source, nor write to any registry or repository.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import hmac
import json
import math
from pathlib import Path
import re
import statistics
import sys

POLICY = "unit02-market-paired-v1"
POLICY_SHA256 = "e42d61619d391a2eaf8d0913351ed49320f6e9c8d2dfda2a24da552e973975d3"
MIN_RACES = 101
CRITICAL = 1.984
MAX_INPUT = 16 * 1024 * 1024
MAX_OUTPUT = 256 * 1024
TOKEN = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"
SHA1 = r"[0-9a-f]{40}"
SHA256 = r"[0-9a-f]{64}"
RUN = r"[1-9]\d{0,19}\.[1-9]\d{0,5}"
TIME = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{3})?Z"


def need(predicate, message):
    if not predicate:
        raise ValueError(message)


def matches(value, pattern):
    return isinstance(value, str) and bool(re.fullmatch(pattern, value, re.ASCII))


def integer(value):
    return type(value) is int and 0 <= value <= 2**53 - 1


def stamp(value):
    need(matches(value, TIME), "timestamps must use ISO UTC")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        need(key not in out, "duplicate JSON object key")
        out[key] = value
    return out


def nonfinite(_):
    raise ValueError("nonfinite JSON number")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256(payload):
    return hashlib.sha256(payload).hexdigest()


def read_pinned(path, expected):
    need(matches(expected, SHA256), "trusted expected envelope hash required")
    with path.open("rb") as file:
        raw = file.read(MAX_INPUT + 1)
    need(len(raw) <= MAX_INPUT, "evidence envelope too large")
    need(hmac.compare_digest(sha256(raw), expected), "evidence envelope hash mismatch")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates, parse_constant=nonfinite)


def losses(market, candidate, winner):
    need(isinstance(market, dict) and isinstance(candidate, dict) and
         set(market) == set(candidate) and 2 <= len(market) <= 40 and
         all(matches(k, TOKEN) for k in market) and winner in market, "invalid or unequal runner fields")
    def loss(vector):
        need(all(type(p) in (float, int) and math.isfinite(p) and 0 < p <= 1 for p in vector.values()),
             "invalid probability")
        need(math.isclose(math.fsum(vector.values()), 1, rel_tol=0, abs_tol=1e-9),
             "probabilities must sum to one")
        return -math.log(vector[winner])
    return loss(candidate), loss(market)


def trusted_race(row, candidate_registered, evaluated, stream, generation, candidate_id):
    race_id = row["race_id"]
    locked, post, final = (stamp(row[field]) for field in ("snapshot_recorded_at", "post_time", "result_recorded_at"))
    need(matches(race_id, TOKEN) and candidate_registered < locked < post < final <= evaluated and
         matches(row.get("snapshot_commit"), SHA1) and matches(row.get("result_commit"), SHA1) and
         matches(row.get("prestart_features_sha256"), SHA256) and
         row["snapshot_commit"] != row["result_commit"], "incomplete pre-start or official result receipt")
    # Compare the immutable forecast payload with the payload attested upstream.
    forecast = {k: row[k] for k in ("race_id", "post_time", "market", "candidate", "prestart_features_sha256")}
    forecast.update(policy_id=POLICY, stream_id=stream, generation=generation, candidate_id=candidate_id)
    need(row.get("forecast_sha256") == sha256(canonical(forecast).encode()), "forecast digest mismatch")
    return race_id, post, losses(row["market"], row["candidate"], row["winner"])


def paper_totals(rows):
    # ROI is nullable, never a selection gate and never inferred from other races.
    if not rows or any(r.get("paper") is None for r in rows):
        return None, None
    stake, payout = 0, 0
    for row in rows:
        paper = row["paper"]
        need(isinstance(paper, dict) and paper.get("result_commit") == row["result_commit"] and
             matches(paper.get("settlement_commit"), SHA1) and
             paper.get("forecast_sha256") == row["forecast_sha256"] and
             integer(paper.get("stake_yen")) and integer(paper.get("payout_yen")) and
             (paper["stake_yen"] > 0 or paper["payout_yen"] == 0),
             "invalid paper settlement receipt")
        stake += paper["stake_yen"]
        payout += paper["payout_yen"]
    need(integer(stake) and integer(payout), "paper totals exceed public representation")
    return stake, payout


def produce(envelope):
    output = {"schema": 1, "production_promotion": False, "records": []}
    if envelope is None:
        return output  # No trusted input means there is nothing to publish.
    need(envelope["schema"] == 1 and envelope["policy_id"] == POLICY and
         envelope["policy_sha256"] == POLICY_SHA256 and
         matches(envelope["registration_commit"], SHA1), "unregistered policy")
    registered = stamp(envelope["registration_recorded_at"])
    windows = envelope["windows"]
    need(isinstance(windows, list) and len(windows) <= 250, "invalid windows")
    keys = set()
    used = {"JRA": set(), "LOCAL": set()}
    endpoints = {}
    for window in windows:
        stream, generation, cid, run_id, commit, at = (window[k] for k in
            ("stream_id", "generation", "candidate_id", "run_id", "source_commit", "evaluated_at"))
        evaluated = stamp(at)
        candidate_registered = stamp(window["candidate_registration_recorded_at"])
        need(matches(window.get("candidate_registration_commit"), SHA1) and
             registered <= candidate_registered < evaluated, "unregistered candidate")
        need(stream in used and integer(generation) and matches(cid, TOKEN) and matches(run_id, RUN)
             and matches(commit, SHA1) and evaluated > registered, "invalid generation identity")
        key = stream, generation, cid
        need(key not in keys, "duplicate generation/candidate")
        keys.add(key)
        rows = window["selected"]
        need(isinstance(rows, list), "invalid selected inventory")
        verified = [trusted_race(row, candidate_registered, evaluated, stream, generation, cid) for row in rows]
        chosen = [p[0] for p in verified]
        chosen_set = set(chosen)
        need(len(chosen_set) == len(chosen) and not (chosen_set & used[stream]), "reused or duplicate race")
        need(all(p[1] > endpoints[stream] for p in verified) if stream in endpoints else True,
             "overlapping evaluation windows")
        need(verified == sorted(verified, key=lambda p: (p[1], p[0])), "noncanonical race order")
        # Source inventory records the ordered, complete eligible frontier, including endpoint ties.
        inventory = [(stamp(item["post_time"]), item["race_id"]) for item in window["eligible_inventory"]]
        need(all(candidate_registered < p <= evaluated and matches(i, TOKEN) for p, i in inventory) and
             inventory == sorted(inventory) and len({i for _, i in inventory}) == len(inventory),
             "invalid eligible frontier")
        frontier = [(p, i) for p, i in inventory
                    if (stream not in endpoints or p > endpoints[stream]) and i not in used[stream]]
        if len(frontier) >= MIN_RACES:
            boundary = frontier[MIN_RACES - 1][0]
            frontier = [(p, i) for p, i in frontier if p <= boundary]
        need(frontier == [(p, i) for i, p, _ in verified], "window differs from first 101 plus endpoint ties")

        mean_a = mean_b = diff = ci = None
        if len(rows) < MIN_RACES:
            status = "held"
            reason = "fewer_than_101_unused_races" if rows else "no_registered_prestart_feature_snapshot"
        else:
            cand, market = zip(*(p[2] for p in verified))
            paired = [a - b for a, b in zip(cand, market)]
            mean_a, mean_b, diff = statistics.mean(cand), statistics.mean(market), statistics.mean(paired)
            margin = CRITICAL * statistics.stdev(paired) / math.sqrt(len(paired))
            ci = [diff - margin, diff + margin]
            status, reason = ("candidate", "mean_and_ci_below_market") if diff < 0 and ci[1] < 0 else (
                "rejected", "market_or_uncertainty_gate_failed")
            used[stream].update(chosen)
            endpoints[stream] = verified[-1][1]

        stake, payout = paper_totals(rows)
        output["records"].append({
            "stream_id": stream, "generation": generation, "candidate_id": cid, "policy_id": POLICY,
            "run_id": run_id, "source_commit": commit, "evaluated_at": at, "status": status, "reason": reason,
            "n_races": len(rows), "candidate_log_loss": mean_a, "market_log_loss": mean_b,
            "mean_paired_difference": diff, "confidence_interval_95": ci,
            "paper_stake_yen": stake, "paper_payout_yen": payout,
        })
    output["records"].sort(key=lambda r: (r["stream_id"], r["generation"], r["candidate_id"]))
    return output


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--envelope", type=Path)
    cli.add_argument("--expected-sha256")
    args = cli.parse_args(argv)
    try:
        need((args.envelope is None) == (args.expected_sha256 is None),
             "supply independently pinned envelope and expected hash together")
        envelope = read_pinned(args.envelope, args.expected_sha256) if args.envelope else None
        if args.envelope:
            need(isinstance(envelope, dict), "invalid evidence object")
        out = canonical(produce(envelope)) + "\n"
        need(len(out.encode("utf-8")) <= MAX_OUTPUT, "public summary is too large")
    except (ValueError, TypeError, KeyError, OSError, OverflowError) as exc:
        print(f"shadow summary refused ({type(exc).__name__})", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(out.encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
