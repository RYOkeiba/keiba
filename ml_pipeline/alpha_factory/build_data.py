"""Resumable monthly historical-data builder. No network in --selftest."""
from __future__ import annotations
import argparse
import calendar
import gzip
import hashlib
import json
import os
import re
import tempfile
import time
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from email.utils import parsedate_to_datetime

from .lockbox import encode

MONTHS = [f"{year}-{month:02}" for year in range(2023, 2026) for month in range(1, 13)]
JRA_CODES = {f"{i:02}" for i in range(1, 11)}


def dates(month):
    y, m = map(int, month.split("-"))
    return [f"{month}-{d:02}" for d in range(1, calendar.monthrange(y, m)[1]+1)]


def good_id(rid, day):
    return (isinstance(rid, str) and re.fullmatch(r"\d{12}", rid) is not None
            and rid[:4] == day[:4] and rid[4:6] in JRA_CODES)


def good_race(rid, day, race):
    if not isinstance(race, dict) or race.get("race_id", rid) != rid or race.get("race_date") != day:
        return False
    hs = race.get("horses")
    if not isinstance(hs, list) or len(hs) < 2 or not all(isinstance(h, dict) for h in hs):
        return False
    ids = [h.get("horse_id") for h in hs]
    return (all(isinstance(h, str) and h for h in ids) and len(ids) == len(set(ids))
            and any(h.get("finish_position") == 1 for h in hs))


def read_json(path):
    path = Path(path)
    if not path.exists():
        return {}
    data = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    return json.loads(data)


def write_gzip(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name+".tmp")
    tmp.write_bytes(gzip.compress(encode(value), compresslevel=6, mtime=0))
    os.replace(tmp, path)


def new_state(month):
    return {"schema": 1, "month": month, "days": {}, "races": {}}


def validate(state, month):
    if state.get("schema") != 1 or state.get("month") != month:
        raise ValueError("invalid checkpoint schema/month")
    allowed = set(dates(month))
    seen = {}
    if not isinstance(state.get("days"), dict) or not isinstance(state.get("races"), dict):
        raise ValueError("invalid checkpoint")
    for day, ids in state["days"].items():
        if (day not in allowed or not isinstance(ids, list) or len(ids) != len(set(ids))
                or not all(good_id(rid, day) for rid in ids)):
            raise ValueError("invalid day index")
        for rid in ids:
            if rid in seen:
                raise ValueError("race id repeated across dates")
            seen[rid] = day
    for rid, race in state["races"].items():
        if rid not in seen or not good_race(rid, seen[rid], race):
            raise ValueError("invalid cached result")
    return seen


def complete(state):
    seen = validate(state, state["month"])
    return set(state["days"]) == set(dates(state["month"])) and set(state["races"]) == set(seen)


def advance(state, discover, fetch_result, checkpoint, seed=None, budget=150,
            deadline=None, sleep=time.sleep):
    """Single serial request stream. All successful responses checkpointed atomically.
    Retries share the same request budget and wall-clock deadline.
    """
    month = state["month"]
    validate(state, month)
    seed = seed or {}
    used = 0
    error = None

    def allowed():
        return used < budget and (deadline is None or time.monotonic() < deadline)

    def request(fn, key):
        nonlocal used
        for attempt in range(3):
            used += 1
            try:
                return fn(key)
            except (HTTPError, URLError, TimeoutError, ConnectionError) as exc:
                delay = 4 ** (attempt + 1)
                if isinstance(exc, HTTPError):
                    # 400 included after a 2026-12-01 production incident: netkeiba returned
                    # HTTP 400 for race.netkeiba.com/result.html?race_id=202408070505 (2024-12
                    # chunk) from the GitHub Actions runner's IP after ~1.5h of sustained
                    # requests across many successive monthly chunks; the identical URL/date
                    # succeeded moments later from a different network, so this was transient
                    # (anti-bot-style throttling), not a malformed request or a parsing bug.
                    # "Fail closed" protections for genuinely unexpected pages (login/anti-bot
                    # HTML, unverified empty calendar) remain in adapters().discover/result,
                    # which raise ValueError, not HTTPError, and are unaffected by this change.
                    if exc.code not in (400, 408, 429, 500, 502, 503, 504):
                        raise
                    header = (exc.headers or {}).get("Retry-After")
                    if header:
                        wait = int(header) if header.isdigit() else parsedate_to_datetime(header).timestamp() - time.time()
                        delay = max(delay, wait)
                elif isinstance(exc, URLError) and not isinstance(exc.reason, OSError):
                    raise
                if attempt == 2 or not allowed() or delay > 120 or (deadline and time.monotonic() + delay >= deadline):
                    raise
                sleep(delay)

    try:
        for day in dates(month):
            if day not in state["days"]:
                if not allowed():
                    break
                ids = sorted(set(request(discover, day)))
                if not all(good_id(rid, day) for rid in ids):
                    raise ValueError("invalid discovery response")
                previous_ids = {rid for values in state["days"].values() for rid in values}
                if previous_ids.intersection(ids):
                    raise ValueError("race id repeated across dates")
                state["days"][day] = ids
                checkpoint(state)
            for rid in state["days"][day]:
                if rid in state["races"]:
                    continue
                race = seed.get(rid)
                if not good_race(rid, day, race):
                    if not allowed():
                        break
                    race = request(fetch_result, rid)
                    if not good_race(rid, day, race):
                        raise ValueError("invalid result page: "+rid)
                # Keep only factual structured fields; no HTML or source credentials.
                state["races"][rid] = race
                checkpoint(state)
            if any(rid not in state["races"] for rid in state["days"][day]):
                break
    except HTTPError as exc:
        error = f"HTTP {exc.code}; stop for owner review"
    except Exception as exc:
        error = f"{type(exc).__name__}: {str(exc)[:150]}"
    checkpoint(state)
    done = complete(state)
    return {"month": month, "requests": used, "days": len(state["days"]),
            "races": len(state["races"]), "status": "BLOCKED" if error else
            "COMPLETE" if done else "PARTIAL", "error": error}


def fetch_day_list(fetch, url, sleep=time.sleep):
    """日付の開催一覧を取得する。netkeibaは開催の無い日に404を返すため、2回連続の404のみ「開催なし」(None)とする。
    一時的な404で実在する開催を取りこぼさないよう1回目は再確認する。他のHTTPエラーは従来どおり失敗させる。"""
    for attempt in range(2):
        try:
            return fetch(url)
        except HTTPError as exc:
            if exc.code != 404:
                raise
            if attempt == 0:
                sleep(4)
    return None


def adapters():
    # Reuse protected parsers and common >=2-second interval without modifying them.
    from ml_pipeline import fetch_historical_results as historical
    from bs4 import BeautifulSoup

    def discover(day):
        compact = day.replace("-", "")
        html = fetch_day_list(historical.netkeiba_fetch, historical.DAY_LIST_URL.format(yyyymmdd=compact))
        if html is None:
            return []
        soup = BeautifulSoup(html, "html.parser")
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        # Fail closed for login/anti-bot/error pages and unexpected calendar structure.
        d = date.fromisoformat(day)
        japanese = f"{d.year}年{d.month}月{d.day}日"
        if "レース" not in title or not any(x in html for x in (day, compact, japanese)):
            raise ValueError("unrecognized calendar response: "+day)
        ids = sorted(set(re.findall(r"/race/(\d{12})", html)))
        # An empty list is accepted only with a recognizable list/no-event marker.
        if not ids and not (soup.select_one("table.race_table_01, .race_list, .RaceList")
                            or re.search(r"開催(?:は|が)?ありません|レース(?:は|が)?ありません|該当するレース", soup.get_text())):
            raise ValueError("unverified empty calendar: "+day)
        return [rid for rid in ids if good_id(rid, day)]

    def result(rid):
        html = historical.netkeiba_fetch(historical.RACE_RESULT_URL.format(race_id=rid))
        return {"race_id": rid, **historical.parse_race_metadata(html),
                "horses": historical.parse_race_result_html(html)}
    return discover, result


def merge_months(directory, output, months=MONTHS, min_races=9000):
    """Publish only after every date/ID is accounted for. Count is a sanity floor, not proof of source completeness."""
    all_races = {}
    counts = {}
    for month in months:
        s = read_json(Path(directory)/f"{month}.json.gz")
        if s.get("month") != month or not complete(s):
            raise ValueError("incomplete month: "+month)
        if all_races.keys() & s["races"].keys():
            raise ValueError("duplicate race across months")
        all_races.update(s["races"])
        counts[month] = len(s["races"])
    if len(all_races) < min_races:
        raise ValueError("race count below sanity floor; review coverage")
    if months == MONTHS and any(sum(n for m, n in counts.items() if m.startswith(str(y))) < 2800
                              for y in range(2023, 2026)):
        raise ValueError("annual race count below sanity floor")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    # Canonical, deterministic gzip and checksum, compatible with alpha_factory.yml.
    target = output/"historical_races.json.gz"
    write_gzip(target, all_races)
    sha = hashlib.sha256(target.read_bytes()).hexdigest()
    (output/"historical_races.json.gz.sha256").write_text(f"{sha}  {target.name}\n")
    (output/"coverage.json").write_bytes(encode({"schema": 1, "months": counts,
                "calendar_days": sum(len(dates(m)) for m in months), "races": len(all_races),
                "sha256": sha, "source": "netkeiba historical structured results"}))


def selftest():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        month = "2024-02"
        a, b = "202405010101", "202405010102"
        day = month+"-01"
        calls = []
        def discover(d):
            calls.append(("day", d))
            return [a, b] if d == day else []
        def race(rid):
            calls.append(("race", rid))
            return {"race_id": rid, "race_date": day, "horses": [
                {"horse_id": "a", "finish_position": 1},
                {"horse_id": "b", "finish_position": 2}]}
        file = root/f"{month}.json.gz"
        save = lambda s: write_gzip(file, s)
        out = advance(new_state(month), discover, race, save, budget=2)
        assert out["status"] == "PARTIAL" and out["requests"] == 2
        state = read_json(file)
        out = advance(state, discover, race, save, budget=1)
        assert out["status"] == "PARTIAL" and a in state["races"] and b in state["races"]
        out = advance(read_json(file), discover, race, save, budget=50)
        assert out["status"] == "COMPLETE" and out["days"] == 29
        assert len(calls) == len(set(calls)) == 31
        merge_months(root, root/"out", [month], min_races=2)
        assert set(read_json(root/"out/historical_races.json.gz")) == {a,b}
        assert (root/"out/historical_races.json.gz.sha256").read_text().startswith(
            hashlib.sha256((root/"out/historical_races.json.gz").read_bytes()).hexdigest())
        other = new_state(month)
        out = advance(other, discover, lambda _: {}, lambda _: None, budget=3)
        assert out["status"] == "BLOCKED" and not other["races"]
        out = advance(other, discover, race, lambda _: None, seed={a: race(a)}, budget=1)
        assert a in other["races"] and b in other["races"]
        delays = []
        def transient(day):
            if not delays:
                raise HTTPError("fixture", 429, "wait", {"Retry-After": "9"}, None)
            return []
        retried = advance(new_state(month), transient, race, save, budget=2, sleep=delays.append)
        assert delays == [9] and retried["requests"] == 2 and retried["days"] == 1
        # 2026-12-01 fix: a transient HTTP 400 (observed from netkeiba under sustained load)
        # must be retried like 429/5xx, not raised immediately as a fatal "stop for owner review".
        delays_400 = []
        calls_400 = []
        def flaky_400(d):
            calls_400.append(d)
            if len(calls_400) == 1:
                raise HTTPError("fixture", 400, "bad request", {}, None)
            return []
        def always_404(url):
            raise HTTPError(url, 404, "not found", {}, None)
        calls_404 = []
        def missing_once(url):
            calls_404.append(url)
            if len(calls_404) == 1:
                raise HTTPError(url, 404, "not found", {}, None)
            return "<title>2025年6月2日のレース情報</title>"
        waits_404 = []
        assert fetch_day_list(always_404, "u", sleep=waits_404.append) is None and waits_404 == [4]
        assert fetch_day_list(missing_once, "u", sleep=lambda _: None) == "<title>2025年6月2日のレース情報</title>"
        assert len(calls_404) == 2, "一時的な404は再確認で救済する"
        def server_error(url):
            raise HTTPError(url, 500, "boom", {}, None)
        try:
            fetch_day_list(server_error, "u", sleep=lambda _: None)
            raise AssertionError("500は失敗させるべき")
        except HTTPError as exc:
            assert exc.code == 500
        retried_400 = advance(new_state(month), flaky_400, race, save, budget=2, sleep=delays_400.append)
        assert retried_400["status"] == "PARTIAL" and retried_400["error"] is None, retried_400
        assert delays_400 == [4] and len(calls_400) == 2, "400は1回リトライして復帰するはず"
        print("build_data selftest PASS: leap day, budget, resume, seed, failure, merge, checksum, transient-400-retry")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--month", choices=MONTHS)
    p.add_argument("--checkpoint")
    p.add_argument("--seed", action="append", default=[])
    p.add_argument("--status")
    p.add_argument("--budget", type=int, default=150)
    p.add_argument("--merge-dir")
    p.add_argument("--output")
    a = p.parse_args()
    if a.selftest:
        selftest()
    elif a.merge_dir and a.output:
        merge_months(a.merge_dir, a.output)
    elif a.month and a.checkpoint and a.status and 1 <= a.budget <= 150:
        state = read_json(a.checkpoint) or new_state(a.month)
        validate(state, a.month)
        seed = {}
        for path in a.seed:
            seed.update(read_json(path))
        discover, fetch_result = adapters()
        status = advance(state, discover, fetch_result,
                         lambda s: write_gzip(a.checkpoint, s),
                         seed=seed, budget=a.budget,
                         deadline=time.monotonic()+600)
        Path(a.status).write_bytes(encode(status))
        print(json.dumps(status, ensure_ascii=False))
    else:
        p.error("provide --selftest, --merge-dir/--output, or monthly checkpoint arguments")
