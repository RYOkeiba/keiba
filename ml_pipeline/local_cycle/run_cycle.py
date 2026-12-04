"""GitHub Actions entry point for LOCAL paper intake, lock, settlement and heartbeat."""

import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta
import json
import os
from urllib.parse import parse_qs, urlsplit

from . import program
from .github_ledger import GitHubLedger, lock_message
from .lifecycle import (
    JST, LimitedVenue, build_plan, digest, eligible, locate, optimistic, prefix,
    settlement, when, with_lock, with_receipt,
)
from .nar import Official, card, odds, refund, url_for


def venue_from(row):
    url = urlsplit(row["program_source"])
    query = parse_qs(url.query)
    if url.hostname != "www.keiba.go.jp" or not url.path.endswith("/RaceList"):
        raise ValueError("invalid official program source")
    codes = query.get("k_babaCode", [])
    if len(codes) != 1 or not codes[0].isascii() or not codes[0].isdecimal() or codes[0] in program.EXCLUDED_MEETINGS:
        raise ValueError("invalid or excluded venue")
    return codes[0]


def post_of(row):
    return when(row["post_time"]) if row["post_time"][-6:-5] in ("+", "-") or row["post_time"].endswith("Z") else when(row["post_time"]+"+09:00")


def group_rows(ledger, day, lookback):
    race_days = {str(day - timedelta(days=n)) for n in range(lookback+1)}
    seen, groups = set(), defaultdict(list)
    for r in ledger["races"]:
        if r.get("stream_id") != "LOCAL" or r.get("race_date") not in race_days or r.get("race_id") in seen:
            continue
        rid = r["race_id"]
        seen.add(rid)
        effective = locate(ledger, rid)[1]
        if not effective.get("cancelled") and effective.get("post_time"):
            groups[(venue_from(effective), effective["race_date"])].append(effective)
    return groups


def coverage_valid(ledger, day):
    key = str(day)
    coverage = ledger.get("local_program_coverage", {}).get(key)
    if not isinstance(coverage, dict) or not isinstance(coverage.get("race_ids"), list):
        return False
    official = coverage["race_ids"]
    existing = {r.get("race_id") for r in ledger["races"]
                if r.get("stream_id") == "LOCAL" and r.get("race_date") == key}
    return bool(official) and len(official) == len(set(official)) and set(official) <= existing


def merged_intake(ledger, planned, day, complete, now):
    updated, added = program.merge_program(ledger, planned)
    if not complete:
        # Valid venues can proceed; incomplete coverage never becomes an intake certificate.
        return updated, added
    certificate = {"race_ids": sorted(r["race_id"] for r in planned), "official_count": len(planned)}
    old = ledger.get("local_program_coverage", {}).get(str(day), {})
    if all(old.get(k) == v for k,v in certificate.items()):
        return updated, added
    certificate["recorded_at"] = now.isoformat(timespec="seconds")
    return {**updated, "local_program_coverage": {**ledger.get("local_program_coverage",{}),
                                                  str(day): certificate}}, added


def cycle(adapter, official, day, mode, live, now=lambda: datetime.now(JST), lookback=1):
    counts = dict(program=0, added=0, lock_ready=0, locked=0, verified=0, settlement_ready=0, settled=0)
    problems = []
    state, _ = adapter.read()
    # A missed 09:50 intake, a partial run, or a missing row makes the next scheduled
    # pass rescan. Fetched data never manufactures a past lock.
    if mode == "intake" or not coverage_valid(state, day):
        try:
            planned, errors = program.collect(day, fetch=official.get)
        except LimitedVenue as exc:
            planned, errors = [], [f"official meeting index HTTP {exc.status}"]
        counts["program"] = len(planned)
        problems.extend(errors)
        if official.limited:
            problems.append("official HTTP 403/429; deferred until next cycle")
        complete = bool(planned) and not errors and not official.limited
        if planned:
            revised, added = merged_intake(state, planned, day, complete, now())
            counts["added"] = len(added)
            if live:
                optimistic(adapter, lambda ledger: merged_intake(ledger, planned, day, complete, now())[0],
                           "LOCAL paper program intake" if mode == "intake" else "LOCAL paper program recovery")
                state, _ = adapter.read()
            else:
                state = revised
        if not complete and not problems:
            problems.append("no verified official coverage")
    else:
        counts["program"] = len(state["local_program_coverage"][str(day)]["race_ids"])
    if mode == "intake":
        return counts, problems

    groups = group_rows(state, day, lookback)
    for (venue, day_text), races in sorted(groups.items()):
        if venue in official.limited:
            continue
        race_day = date.fromisoformat(day_text)
        try:
            for r in sorted(races, key=post_of):
                rid = r["race_id"]
                if not live and (r.get("ticket_plan") or race_day != day):
                    continue
                if live and r.get("ticket_plan") and not r.get("lock_receipt"):
                    if not r["ticket_plan"].get("actions"):
                        continue
                    try:
                        evidence = adapter.recover_receipt(r)
                        if evidence:
                            receipt, earlier, commit = evidence
                            prefix(receipt, earlier, commit, r)
                            adapter.attest(r, receipt)
                            verified = optimistic(adapter, lambda x: with_receipt(x,rid,receipt,earlier,commit), "LOCAL paper lock evidence")
                            counts["verified"] += int(bool(verified))
                    except ValueError as exc:
                        problems.append(f"{rid}: receipt pending: {exc}")
                    continue
                if r.get("ticket_plan") or race_day != day:
                    continue
                post = post_of(r)
                if not eligible(post.isoformat(), now()):
                    continue
                try:
                    race_number = r["race_number"]
                    card_url = url_for("DebaTable",race_day,venue,race_number)
                    odds_url = url_for("OddsTanFuku",race_day,venue,race_number)
                    lineup = card(official.get(card_url),race_day,r["basho"],race_number,post)
                    snapshot, market = odds(official.get(odds_url),race_day,r["basho"],race_number,post,lineup)
                    # Legacy rows may store naive JST; only retain an unambiguous zoned pre-start row.
                    if r["post_time"] != post.isoformat():
                        raise ValueError("legacy post_time format; no autonomous lock")
                    expected_entrants = r.get("head_count")
                    if expected_entrants is not None and len(lineup) != expected_entrants:
                        raise ValueError("registered headcount differs from official card")
                    update = build_plan(r,now(),snapshot.isoformat(),market)
                    update["ticket_plan"].update(market_at=snapshot.isoformat(), market_sha256=digest(market),
                                                 card_sha256=digest(lineup), selection_sha256=digest(update["entries"]),
                                                 source_inputs=[{"horse_number":v["horse_number"],"win_odds":v["win_odds"],
                                                                  "last5_top3":v["last5_top3"],"withdrawn":v["withdrawn"]}
                                                                 for v in sorted(market,key=lambda v:v["horse_number"])],
                                                 card_source=card_url, market_source=odds_url,
                                                 actions={"run_id": adapter.run, "run_attempt":adapter.attempt})
                    counts["lock_ready"] += 1
                    if live:
                        result = optimistic(
                            adapter, lambda x: with_lock(x,rid,r["post_time"],update,now()),
                            lock_message(rid,adapter.run,adapter.attempt),
                        )
                        if not result:
                            continue
                        counts["locked"] += 1
                        written = {**r, **update}
                        receipt, earlier, commit = adapter.read_receipt(written,result["commit"])
                        prefix(receipt, earlier, commit, written)
                        adapter.attest(written,receipt)
                        attached = optimistic(adapter, lambda x: with_receipt(x,rid,receipt,earlier,commit), "LOCAL paper lock evidence")
                        counts["verified"] += int(bool(attached))
                except ValueError as exc:
                    problems.append(f"{rid}: lock pending: {exc}")
            eligible_results = [r for r in races if now() >= post_of(r)
                                and r.get("lock_receipt",{}).get("run_id")]
            if not eligible_results:
                continue
            page = official.get(url_for("RefundMoneyList",race_day,venue))
            for r in eligible_results:
                rid = r["race_id"]
                try:
                    final = refund(page,race_day,venue,r["basho"],r["race_number"])
                    if final is None:
                        continue
                    identity, finish, pays = final
                    def apply(ledger):
                        latest = locate(ledger,rid)[1]
                        version = latest.get("result_version",1)
                        present = latest.get("final_ticket_odds",{})
                        if latest.get("official_result_id") == identity:
                            expected = {"source":identity,"finish":finish,"values":{k: v/100 for k,v in pays.items()}}
                            if present != expected:
                                version += 1  # Number distinct official payloads locally; no source ordinal.
                        return settlement(ledger,rid,identity,version,finish,pays)
                    observed, _ = adapter.read()
                    if apply(observed) != observed:
                        counts["settlement_ready"] += 1
                    if live:
                        wrote = optimistic(adapter,apply,"LOCAL official paper settlement " + rid)
                        counts["settled"] += int(bool(wrote))
                except ValueError as exc:
                    problems.append(f"{rid}: settlement pending: {exc}")
        except LimitedVenue as exc:
            problems.append(f"venue {venue}: deferred after official HTTP {exc.status}")
    return counts, problems


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode",choices=["intake","cycle"],required=True)
    parser.add_argument("--date",type=date.fromisoformat)
    parser.add_argument("--live",action="store_true")
    opts = parser.parse_args()
    if opts.live and (os.environ.get("GITHUB_REF") != "refs/heads/main" or os.environ.get("LOCAL_PAPER_WRITE_ENABLED") != "yes"):
        raise SystemExit("live write requires approved workflow environment and main")
    now = datetime.now(JST)
    if opts.live and opts.date is not None and opts.date != now.date():
        raise SystemExit("do not write historical dates with this command")
    adapter = GitHubLedger(os.environ["GITHUB_TOKEN"],live=opts.live)
    info = {"run_id":adapter.run,"run_attempt":adapter.attempt,"mode":opts.mode,"writes_enabled":opts.live,
            "started_at":now.isoformat(timespec="seconds")}
    try:
        counts, issues = cycle(adapter, Official(),opts.date or now.date(),opts.mode,opts.live)
        info.update(counts=counts,issues=issues,result="degraded" if issues else "success")
    except LimitedVenue as exc:
        info.update(result="deferred",issues=[f"official meeting index HTTP {exc.status}"])
    except Exception as exc:
        # Keep credentials and source bytes out of persistent logs.
        info.update(result="failed",issues=[f"{type(exc).__name__}: {exc}"])
    if opts.live:
        try:
            info["ledger_observation"] = adapter.observe_publication()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            info["result"] = "degraded"
            info["issues"].append(f"LOCAL publication observation unavailable: {type(exc).__name__}")
    info["finished_at"] = datetime.now(JST).isoformat(timespec="seconds")
    print(json.dumps(info,ensure_ascii=False),flush=True)
    with open(os.environ.get("RUNNER_TEMP","/tmp")+"/local-cycle-heartbeat.json","w",encoding="utf-8") as f:
        json.dump(info,f,ensure_ascii=False)
    if opts.live:
        adapter.heartbeat(info)
    return 0 if info["result"]=="success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
