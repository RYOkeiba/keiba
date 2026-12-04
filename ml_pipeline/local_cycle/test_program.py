import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from ml_pipeline.local_cycle.program import main
from urllib.parse import urlsplit

from ml_pipeline.local_cycle.program import collect, meeting_codes, merge_program, parse_expected, scan_meeting

DAY = date(2026, 12, 3)
QUERY = "k_raceDate=2026%2F12%2F03"


def anchor(kind, code, number=None, date_query=QUERY):
    tail = "" if number is None else f"&amp;k_raceNo={number}"
    qs = f"{date_query}&amp;k_babaCode={code}{tail}"
    return f'<a href="/KeibaWeb/TodayRaceInfo/{kind}?{qs}">公式{name(number)}</a>'


def name(n):
    return f" {n}R" if n else ""


def card(place="大井", code="20", numbers=(1, 2)):
    rows = "".join(
        f'<tr class="data"><td>{n}R</td><td>14:{30+n:02d}</td><td></td><td></td>'
        f'<td>{anchor("DebaTable", code, n)}</td><td>右1200m</td><td></td><td></td><td>10</td><td></td></tr>'
        for n in numbers
    )
    return (f'<section class="raceTable"><table><tr><th>2026年12月3日（木） {place}競馬　当日メニュー</th></tr>'
            f'{rows}</table><table class="changeInfo"><tr class="data"><td>1R</td><td>2</td></tr></table></section>')


class ProgramTest(unittest.TestCase):
    def test_official_index_only_same_day(self):
        html = anchor("RaceList", "20") + anchor("RaceList", "27") + anchor(
            "RaceList", "23", date_query="k_raceDate=2026%2F12%2F04")
        self.assertEqual(meeting_codes(html, DAY), ["20", "27"])

    def test_preserves_dedicated_and_existing_flags(self):
        scheduled = scan_meeting(card(numbers=range(1, 13)), DAY, "20")
        old = {"races": [{**scheduled[10], "external_field": {"ok": True},
                          "lock_verification": "unverified_timing"}]}
        merged, added = merge_program(old, scheduled)
        self.assertEqual(len(added), 11)
        self.assertIs(merged["races"][0], old["races"][0])
        self.assertNotIn("ticket_plan", merged["races"][1])

    def test_gap_rejected(self):
        with self.assertRaisesRegex(ValueError, "gap"):
            scan_meeting(card(numbers=(1, 3)), DAY, "20")

    def test_partial_venue_failure_reported(self):
        def fetch(url):
            parts = urlsplit(url)
            if parts.path.endswith("TodayRaceInfoTop"):
                return anchor("RaceList", "20") + anchor("RaceList", "27")
            if "k_babaCode=27" in parts.query:
                return "<html>not a race program</html>"
            return card()
        races, issues = collect(DAY, fetch)
        self.assertEqual(len(races), 2)
        self.assertEqual(len(issues), 1)
        self.assertIn("venue 27", issues[0])

    def test_banei_kept_out_of_thoroughbred_ledger(self):
        def fetch(url):
            if urlsplit(url).path.endswith("TodayRaceInfoTop"):
                return anchor("RaceList", "3") + anchor("RaceList", "20")
            self.assertIn("k_babaCode=20", urlsplit(url).query)
            return card()
        rows, issues = collect(DAY, fetch, expected_counts={"20": 2})
        self.assertEqual(len(rows), 2)
        self.assertEqual(issues, [])

    def test_expected_coverage_detects_missing_venue_and_contiguous_truncation(self):
        def fetch(url):
            if urlsplit(url).path.endswith("TodayRaceInfoTop"):
                return anchor("RaceList", "20")
            return card(numbers=(1, 2))
        _, issues = collect(DAY, fetch, expected_counts={"20": 3, "27": 12})
        self.assertEqual(issues, ["venue 27: absent from the official meeting index",
                                  "venue 20: expected 3 races, got 2"])

    def test_expected_coverage_rejects_duplicate_or_excluded_venue(self):
        for items in (["20=12", "20=11"], ["3=12"], ["20=0"]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                parse_expected(items)

    def test_incomplete_run_never_writes_candidate(self):
        with TemporaryDirectory() as work:
            existing, output = Path(work) / "input.json", Path(work) / "output.json"
            existing.write_text('{"races": []}', encoding="utf-8")
            with patch("sys.argv", ["program", "--date", DAY.isoformat(),
                                   "--existing", str(existing), "--output", str(output),
                                   "--expect-meeting", "20=12"]), patch(
                       "ml_pipeline.local_cycle.program.collect", return_value=([], ["incomplete"])) as read:
                self.assertEqual(main(), 1)
                read.assert_called_once_with(DAY, expected_counts={"20": 12})
            self.assertFalse(output.exists())
            self.assertEqual(existing.read_text(encoding="utf-8"), '{"races": []}')


if __name__ == "__main__":
    unittest.main()
