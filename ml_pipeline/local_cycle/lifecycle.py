"""Pure, fail-closed transitions for the simulated LOCAL ledger."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import hashlib
import json
import re

JST = timezone(timedelta(hours=9))
EARLIEST = timedelta(minutes=75)
LATEST = timedelta(minutes=15)
MARKS = ("◎", "○", "▲", "★")
SHA = re.compile(r"[0-9a-f]{40}\Z")


def when(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("unqualified timestamp")
    return stamp


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def eligible(post, now):
    return LATEST <= when(post) - now <= EARLIEST


class LimitedVenue(OSError):
    """Stop requests for this meeting until the next pass."""

    def __init__(self, status=429):
        self.status = status
        super().__init__(f"official HTTP {status}; venue deferred")


class StaleSnapshot(Exception):
    """Retry transition against the latest GitHub blob, never force-write."""


def build_plan(race, now, market_at, runners):
    if race.get("stream_id") != "LOCAL" or race.get("cancelled") or race.get("ticket_plan"):
        raise ValueError("race is not available for a new LOCAL lock")
    if not eligible(race["post_time"], now):
        raise ValueError("outside 15–75 minute lock window")
    snap = when(market_at)
    if not eligible(race["post_time"], snap) or snap > now or now - snap > timedelta(minutes=10):
        raise ValueError("invalid/stale pre-start snapshot")
    items = []
    seen = set()
    for runner in runners:
        number, name = runner["horse_number"], runner["horse_name"]
        if type(number) is not int or number < 1 or number in seen or not isinstance(name, str) or not name:
            raise ValueError("invalid or duplicate runner")
        seen.add(number)
        if runner.get("withdrawn"):
            continue
        try:
            odds = Decimal(str(runner["win_odds"]))
        except (KeyError, InvalidOperation) as exc:
            raise ValueError("missing or invalid official odds") from exc
        if not odds.is_finite() or odds < 1:
            raise ValueError("invalid official odds")
        history = runner["last5_top3"]
        if type(history) is not int or not 0 <= history <= 5:
            raise ValueError("missing or invalid race history")
        items.append((odds, number, name, history))
    if len(items) < 4:
        raise ValueError("less than four eligible runners")
    ranked = sorted(items)
    star = min(ranked[3:], key=lambda x: (-x[3], x[0], x[1]))
    pick = dict(zip(MARKS, [x[1] for x in [*ranked[:3], star]]))
    by_number = {k: m for m, k in pick.items()}
    combinations = (("◎", "○", 3000), ("◎", "▲", 2500), ("◎", "★", 2000), ("○", "▲", 1500), ("▲", "★", 1000))
    tickets = []
    for a, b, amount in combinations:
        x, y = sorted((pick[a], pick[b]))
        tickets.append({"type": "wide", "numbers": [x, y], "amount": amount, "label": f"ワイド {x}-{y}"})
    inverse = {number: 1 / Fraction(odds) for odds, number, _, _ in ranked}
    scale = sum(inverse.values())
    market = {str(n): str(weight / scale) for n, weight in sorted(inverse.items())}
    return {
        "entries": [{"horse_number": k, "horse_name": name, "mark": by_number.get(k, "")}
                    for _, k, name, _ in sorted(items, key=lambda x: x[1])],
        "ticket_plan": {"locked_at": now.isoformat(timespec="seconds"), "tickets": tickets,
                        "model_version":"market-baseline-plan-f-v1",
                        "research_prediction":{"method":"normalized_inverse_win_odds_rational_v1",
                                               "probabilities":market,"status":"market_baseline_only"}},
        "lock_verification": "unverified_timing",
        "notes": "経路検証ベースライン（モデル未実装／仮想）",
    }


def ref_match(row, race_id):
    return row.get("stream_id") == "LOCAL" and row.get("race_id") == race_id


def locate(ledger, race_id):
    matches = [(i, r) for i, r in enumerate(ledger["races"]) if ref_match(r, race_id)]
    if not matches:
        raise ValueError("missing LOCAL race")
    versions = [(r.get("result_version", 1), i, r) for i, r in matches]
    if any(type(v) is not int or v < 1 for v, _, _ in versions):
        raise ValueError("invalid LOCAL result version")
    distinct = {v: {canonical(r) for version, _, r in versions if version == v} for v, _, _ in versions}
    if any(len(v) != 1 for v in distinct.values()):
        raise ValueError("conflicting same-version LOCAL result")
    _, idx, old = max(versions, key=lambda v: (v[0], v[1]))
    return idx, old


def with_lock(ledger, race_id, captured_post, update, now):
    i, old = locate(ledger, race_id)
    if old.get("ticket_plan"):
        return ledger
    if old.get("cancelled") or old.get("official_result_id") or old["post_time"] != captured_post or not eligible(old["post_time"], now):
        raise ValueError("race revised, final, cancelled, or outside lock window")
    if set(update) != {"entries", "ticket_plan", "lock_verification", "notes"}:
        raise ValueError("unexpected lock mutation")
    out = deepcopy(ledger)
    out["races"][i].update(update)
    return out


def native_attribution(receipt):
    source = receipt.get("server_attribution") or {}
    return (source.get("author") == "github-actions[bot]" and source.get("committer") == "web-flow"
            and source.get("verification") == "valid" and source.get("path") == "monitor/public/local_races.json"
            and bool(SHA.fullmatch(source.get("blob", ""))))


def prefix(receipt, parent_row, committed_row, current_row):
    """Check first addition, exact same plan, run metadata and server commit time."""
    if (receipt.get("source") != "github_api_commit" or not SHA.fullmatch(receipt.get("commit", ""))
            or not SHA.fullmatch(receipt.get("parent", "")) or receipt["parent"] == receipt["commit"] or not native_attribution(receipt)
            or not re.fullmatch(r"[1-9]\d*", str(receipt.get("run_id", "")))
            or not re.fullmatch(r"[1-9]\d*", str(receipt.get("run_attempt", "")))):
        raise ValueError("invalid GitHub Actions evidence identifiers")
    rid = current_row.get("race_id")
    if (not all(ref_match(row, rid) for row in (parent_row, committed_row, current_row))
            or parent_row.get("ticket_plan") or not committed_row.get("ticket_plan")
            or committed_row["ticket_plan"] != current_row.get("ticket_plan")
            or parent_row.get("post_time") != committed_row.get("post_time")
            or committed_row.get("post_time") != current_row.get("post_time")
            or digest(current_row["ticket_plan"]) != receipt.get("plan_sha256")):
        raise ValueError("not the first matching LOCAL plan")
    recorded = when(receipt["recorded_at"])
    if not (when(receipt["run_started_at"]) <= recorded and eligible(current_row["post_time"], recorded)
            and when(current_row["ticket_plan"]["locked_at"]) <= recorded):
        raise ValueError("GitHub commit time outside eligible window or invalid run order")


def with_receipt(ledger, race_id, receipt, parent_row, committed_row):
    idx, old = locate(ledger, race_id)
    prefix(receipt, parent_row, committed_row, old)
    if old.get("lock_receipt"):
        if old["lock_receipt"] != receipt:
            raise ValueError("already has a different lock receipt")
        return ledger
    out = deepcopy(ledger)
    out["races"][idx].update(lock_verification="verified", lock_receipt=deepcopy(receipt))
    return out


def settlement(ledger, race_id, official_id, version, finish, payouts_yen):
    """Process full official wide refunds (yen per 100); never guess an absent refund."""
    idx, old = locate(ledger, race_id)
    if (type(version) is not int or version < 1 or not official_id or len(finish) != 3
            or len(set(finish)) != 3 or any(type(n) is not int or n <= 0 for n in finish)):
        raise ValueError("only explicit final, unambiguous result supported")
    numbers = sorted(finish)
    expected = {f"wide:{a}-{b}" for i, a in enumerate(numbers) for b in numbers[i+1:]}
    if set(payouts_yen) != expected or any(type(n) is not int or n <= 0 or n % 10 for n in payouts_yen.values()):
        raise ValueError("missing or invalid full official wide refund")
    update = {"final_status": "確定", "official_result_id": official_id, "result_version": version,
              "final_ticket_odds": {"source": official_id, "finish": list(finish),
                                    "values": {k: v / 100 for k, v in sorted(payouts_yen.items())}}}
    prev = old.get("result_version", 1)
    if old.get("official_result_id"):
        if old["official_result_id"] != official_id:
            raise ValueError("official result identity changed")
        if version < prev:
            return ledger
        if version == prev:
            if all(old.get(k) == v for k, v in update.items()):
                return ledger
            raise ValueError("same-version official result conflicts")
        if version != prev + 1:
            raise ValueError("missing intervening result revision")
        # The official page has no source ordinal. A previously superseded exact
        # payload may be a stale cache/responses out of order, not a new correction.
        if any(ref_match(row, race_id) and row.get("official_result_id") == official_id
               and row.get("final_ticket_odds") == update["final_ticket_odds"] for row in ledger["races"]):
            raise ValueError("previously superseded official payload reappeared; hold for verification")
    elif version != 1:
        raise ValueError("initial result version must be one")
    # A malformed or legacy receipt is left unavailable to this automated settlement.
    receipt = old.get("lock_receipt") or {}
    if (old.get("lock_verification") != "verified" or not old.get("ticket_plan")
            or not receipt.get("run_id") or receipt.get("source") != "github_api_commit" or not native_attribution(receipt)
            or not SHA.fullmatch(receipt.get("commit", ""))
            or digest(old["ticket_plan"]) != receipt.get("plan_sha256")
            or not eligible(old["post_time"], when(receipt["recorded_at"]))):
        raise ValueError("no qualifying automated first-write receipt")
    tickets = old["ticket_plan"]["tickets"]
    try:
        stake = sum(t["amount"] for t in tickets)
        payout = sum(payouts_yen.get(f"wide:{t['numbers'][0]}-{t['numbers'][1]}", 0) * t["amount"] // 100 for t in tickets)
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("invalid stored Plan F tickets") from exc
    if (len(tickets) != 5 or stake != 10000 or any(t["type"] != "wide" or type(t["amount"]) is not int
            or t["amount"] <= 0 or t["amount"] % 100 or len(t["numbers"]) != 2
            or t["numbers"][0] >= t["numbers"][1] for t in tickets)):
        raise ValueError("invalid stored Plan F amounts or combinations")
    update["paper_settlement"] = {"stake_yen": stake, "payout_yen": payout, "profit_yen": payout - stake}
    prediction = old["ticket_plan"].get("research_prediction", {})
    probabilities = prediction.get("probabilities", {})
    update["research_outcome"] = {"official_winner":str(finish[0]),
                                  "prediction_status":("market_baseline_scorable"
                                  if str(finish[0]) in probabilities else "unscorable_no_prestart_probability")}
    out = deepcopy(ledger)
    if old.get("official_result_id"):
        out["races"].append({**old, **update})
    else:
        out["races"][idx].update(update)
    return out


def optimistic(adapter, transition, message, attempts=3):
    for _ in range(attempts):
        snapshot, version = adapter.read()
        updated = transition(snapshot)
        if updated is snapshot or updated == snapshot:
            return None
        try:
            return adapter.write(updated, version, message)
        except StaleSnapshot:
            continue
    raise StaleSnapshot("compare-and-swap retries exhausted")


def venue_pass(venues, run_venue):
    outcome = {}
    for venue in venues:
        try:
            outcome[venue] = run_venue(venue)
        except LimitedVenue:
            outcome[venue] = "deferred: HTTP 429"
    return outcome
