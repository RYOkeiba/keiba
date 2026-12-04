"""Read NAR race programs into LOCAL skeletons, without creating locks or settlements."""

import argparse
import datetime as dt
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

HOST = "https://www.keiba.go.jp/KeibaWeb/TodayRaceInfo/"
SLUGS = {"20": "ohi", "23": "kasamatsu", "27": "sonoda", "19": "funabashi", "21": "kawasaki"}
EXCLUDED_MEETINGS = {"3"}  # Banei is outside the thoroughbred LOCAL ledger.
RACE_NO = re.compile(r"([1-9][0-9]?)R$")
POST_TIME = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d$")


def norm(parts):
    return " ".join("".join(parts).split())


class RacePage(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.rows, self.links, self.row, self.cell = [], [], None, None
        self.program_row = False
        self.sections, self.tables = [], []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "section":
            self.sections.append("raceTable" in attrs.get("class", "").split())
        if tag == "table":
            self.tables.append(any(self.sections) and not attrs.get("class"))
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
            if self.cell is not None:
                self.cell[1].append(attrs["href"])
        if tag == "tr":
            self.row = []
            self.program_row = bool(self.tables and self.tables[-1])
        if tag in ("td", "th") and self.row is not None:
            self.cell = ([], [])

    def handle_data(self, data):
        if self.cell is not None:
            self.cell[0].append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.row is not None and self.cell is not None:
            self.row.append((norm(self.cell[0]), self.cell[1]))
            self.cell = None
        if tag == "tr" and self.row is not None:
            if self.program_row:
                self.rows.append(self.row)
            self.row, self.cell = None, None
        if tag == "table" and self.tables:
            self.tables.pop()
        if tag == "section" and self.sections:
            self.sections.pop()


def nar_params(href, endpoint, date):
    url = urlsplit(href)
    if url.netloc and url.netloc != "www.keiba.go.jp":
        return {}
    if url.path.rsplit("/", 1)[-1] != endpoint:
        return {}
    query = parse_qs(url.query)
    params = {k: v[0] for k, v in query.items() if len(v) == 1}
    return params if params.get("k_raceDate") == date.strftime("%Y/%m/%d") else {}


def meeting_codes(html, date):
    codes = {nar_params(h, "RaceList", date).get("k_babaCode") for h in RacePage(html).links}
    return sorted(c for c in codes if c and c.isascii() and c.isdecimal())


def program_url(endpoint, date, code=None):
    args = {"k_raceDate": date.strftime("%Y/%m/%d")}
    if code is not None:
        args["k_babaCode"] = code
    return HOST + endpoint + "?" + urlencode(args)


def scan_meeting(html, date, code):
    page = RacePage(html)
    jp_day = f"{date.year}年{date.month}月{date.day}日"
    headers = [
        re.search(re.escape(jp_day) + r"(?:（[^）]+）|\([^)]*\))?\s*(\S+)競馬\s*当日メニュー", row[0][0])
        for row in page.rows if len(row) == 1
    ]
    courses = {m.group(1) for m in headers if m}
    if len(courses) != 1:
        raise ValueError(f"{code}: exact program date and course header missing")
    course = courses.pop()
    rows = {}
    for row in page.rows:
        number = RACE_NO.fullmatch(row[0][0]) if row else None
        if number is None:
            continue
        n = int(number.group(1))
        if len(row) < 9 or n in rows:
            raise ValueError(f"{course} {n}R: duplicate or malformed row")
        time, name = row[1][0], row[4][0]
        cancelled = any("取止" in c[0] or "競走中止" in c[0] or "開催中止" in c[0] for c in row[1:6])
        links = [nar_params(h, "DebaTable", date) for h in row[4][1]]
        valid_link = any(p.get("k_babaCode") == code and p.get("k_raceNo") == str(n) for p in links)
        if not cancelled and (not POST_TIME.fullmatch(time) or not valid_link or not name):
            raise ValueError(f"{course} {n}R: official card or start time is missing")
        dist = re.search(r"(\d+)\s*[mｍ]", row[5][0])
        slug = SLUGS.get(code, "nar-" + code)
        rows[n] = {
            "stream_id": "LOCAL", "race_id": f"{date:%Y%m%d}-{slug}-{n}r", "race_date": date.isoformat(),
            "post_time": f"{date.isoformat()}T{time}:00+09:00" if POST_TIME.fullmatch(time) else None,
            "basho": course, "race_number": n, "race_name": name or "開催中止",
            "distance_m": int(dist.group(1)) if dist else None,
            "head_count": int(row[8][0]) if row[8][0].isdigit() else None,
            "entries": [], "provisional": True, "cancelled": cancelled, "program_source": program_url("RaceList", date, code),
            "notes": "出走予定のみ／未ロック・未精算（経路検証、モデル未実装）",
        }
    if not rows or sorted(rows) != list(range(1, max(rows) + 1)):
        raise ValueError(f"{course}: race-number gap or empty program")
    return list(rows.values())


def fetch_page(url):
    request = Request(url, headers={"User-Agent": "RYOkeiba program audit (read-only)"})
    with urlopen(request, timeout=12) as response:
        if urlsplit(response.geturl()).netloc != "www.keiba.go.jp":
            raise ValueError("unexpected redirect host")
        payload = response.read(2_000_001)
        if len(payload) > 2_000_000:
            raise ValueError("official page exceeds size limit")
        return payload.decode(response.headers.get_content_charset() or "utf-8", errors="strict")


def collect(date, fetch=fetch_page, expected_counts=None):
    codes = meeting_codes(fetch(program_url("TodayRaceInfoTop", date)), date)
    if not codes:
        raise ValueError("no official meeting links found; cannot establish coverage")
    codes = [code for code in codes if code not in EXCLUDED_MEETINGS]
    scheduled, issues = [], []
    if expected_counts is not None:
        for code in sorted(set(expected_counts) - set(codes)):
            issues.append(f"venue {code}: absent from the official meeting index")
        for code in sorted(set(codes) - set(expected_counts)):
            issues.append(f"venue {code}: not in the expected meeting list")
    for code in codes:
        try:
            rows = scan_meeting(fetch(program_url("RaceList", date, code)), date, code)
            if expected_counts is not None and code in expected_counts and len(rows) != expected_counts[code]:
                issues.append(f"venue {code}: expected {expected_counts[code]} races, got {len(rows)}")
            scheduled.extend(rows)
        except (OSError, ValueError) as exc:
            issues.append(f"venue {code}: {exc}")
    return scheduled, issues


def merge_program(existing, scheduled):
    old = existing.get("races")
    if not isinstance(old, list):
        raise ValueError("existing data must contain a races array")
    def key(row):
        return row["race_date"], row["basho"], int(row["race_number"])
    by_key = {}
    groups = {}
    keys_by_id = {}
    by_id = {r.get("race_id") for r in old}
    for row in old:
        if row.get("stream_id") != "LOCAL":
            continue
        race_key = key(row)
        race_id = row.get("race_id")
        if not isinstance(race_id, str) or not race_id:
            raise ValueError("invalid existing LOCAL race identity")
        if keys_by_id.setdefault(race_id, race_key) != race_key:
            raise ValueError("existing LOCAL race identity reused across program keys")
        groups.setdefault(race_key, []).append(row)
        by_key.setdefault(race_key, row)
    for rows in groups.values():
        if len(rows) < 2:
            continue
        versions = [row.get("result_version") for row in rows]
        first = rows[0]
        if (any(type(v) is not int or v < 1 for v in versions)
                or sorted(versions) != list(range(1, len(rows)+1))
                or not first.get("official_result_id")
                or any(row.get("race_id") != first["race_id"]
                    or row.get("official_result_id") != first["official_result_id"]
                    or row.get("ticket_plan") != first.get("ticket_plan")
                    or row.get("lock_receipt") != first.get("lock_receipt") for row in rows)):
            raise ValueError("conflicting existing LOCAL version lineage; no automatic write")
    new = []
    for row in scheduled:
        if key(row) in by_key:
            continue
        if row["race_id"] in by_id:
            raise ValueError(f"race identifier conflict: {row['race_id']}")
        new.append(row)
        by_key[key(row)] = row
        by_id.add(row["race_id"])
    return {**existing, "races": [*old, *new]}, new


def parse_expected(items):
    expected = {}
    for item in items:
        match = re.fullmatch(r"([0-9]{1,2})=([1-9][0-9]?)", item)
        if match is None:
            raise ValueError("expected meeting must have the form CODE=RACES")
        code, count = match.groups()
        if code in expected or code in EXCLUDED_MEETINGS:
            raise ValueError(f"duplicate or excluded expected meeting: {code}")
        expected[code] = int(count)
    return expected or None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", type=dt.date.fromisoformat, required=True)
    parser.add_argument("--existing", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--expect-meeting", action="append", default=[], metavar="CODE=RACES",
                        help="repeat for every in-scope venue to verify exact coverage")
    args = parser.parse_args()
    try:
        scheduled, issues = collect(args.date, expected_counts=parse_expected(args.expect_meeting))
        merged, new = merge_program(json.loads(args.existing.read_text()), scheduled)
        print(json.dumps({"scheduled": len(scheduled), "added": len(new), "complete": not issues,
                          "issues": issues}, ensure_ascii=False))
        if issues:
            return 1
        if args.output:
            if args.output.resolve() == args.existing.resolve():
                raise ValueError("refusing an in-place write; preserve the input snapshot")
            args.output.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"program incomplete: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

