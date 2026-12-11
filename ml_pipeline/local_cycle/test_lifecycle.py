import unittest
from copy import deepcopy
from datetime import timedelta

from .lifecycle import (
    StaleSnapshot, LimitedVenue, build_plan, digest, eligible, locate, optimistic,
    settlement, venue_pass, when, with_lock, with_receipt,
)


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.rid = "20261204-ohi-8r"
        self.post = "2026-12-04T18:20:00+09:00"
        self.now = when("2026-12-04T17:50:00+09:00")
        self.jra = {"race_id": self.rid, "stream_id": "JRA", "entries": ["UNCHANGED"], "ticket_plan": {"external": True}}
        self.local = {"race_id": self.rid, "stream_id": "LOCAL", "post_time": self.post, "unknown": {"keep": 1}}
        self.ledger = {"races": [self.jra, self.local], "unknown": True}
        self.runners = [
            {"horse_number": n, "horse_name": f"horse{n}", "win_odds": o, "last5_top3": c, "withdrawn": s}
            for n, o, c, s in [(1, 2, 0, False), (2, 3, 2, False), (3, 5, 3, False),
                               (4, 6, 3, False), (5, 7, 5, False), (6, 8, 5, False), (7, 1, 0, True)]
        ]
        self.update = build_plan(self.local, self.now, self.now.isoformat(), self.runners)
        self.locked = with_lock(self.ledger, self.rid, self.post, self.update, self.now)
        self.row = locate(self.locked, self.rid)[1]
        self.receipt = {"source": "github_api_commit", "commit": "a" * 40, "parent": "b" * 40,
                        "recorded_at": (self.now + timedelta(seconds=5)).isoformat(),
                        "run_started_at": (self.now - timedelta(seconds=5)).isoformat(),
                        "run_id": "1", "run_attempt": "1", "plan_sha256": digest(self.update["ticket_plan"]),
                        "server_attribution": {"author":"github-actions[bot]", "committer":"web-flow",
                                               "verification":"valid", "path":"monitor/public/local_races.json",
                                               "blob":"d" * 40}}
        self.verified = with_receipt(self.locked, self.rid, self.receipt, self.local, self.row)
        self.payouts = {"wide:1-2": 210, "wide:1-3": 440, "wide:2-3": 840}

    def test_window_inclusive_with_one_second_outside(self):
        post = when(self.post)
        for m in (15, 75):
            self.assertTrue(eligible(self.post, post - timedelta(minutes=m)))
        self.assertFalse(eligible(self.post, post - timedelta(minutes=75, seconds=1)))
        self.assertFalse(eligible(self.post, post - timedelta(minutes=14, seconds=59)))

    def test_mark_picking_ties_and_withdrawals(self):
        marks = {x["mark"]: x["horse_number"] for x in self.row["entries"] if x["mark"]}
        self.assertEqual(marks, {"◎": 1, "○": 2, "▲": 3, "★": 5})
        self.assertEqual(sum(t["amount"] for t in self.row["ticket_plan"]["tickets"]), 10000)
        from fractions import Fraction
        prediction = self.row["ticket_plan"]["research_prediction"]
        self.assertEqual(sum(map(Fraction,prediction["probabilities"].values())), Fraction(1,1))
        self.assertNotIn("7",prediction["probabilities"])
        self.assertEqual(self.update, build_plan(self.local, self.now, self.now.isoformat(), self.runners[::-1]))

    def test_429_skips_only_venue_and_no_retry_in_pass(self):
        attempts = []
        def visit(venue):
            attempts.append(venue)
            if venue == "20":
                raise LimitedVenue()
            return 12
        self.assertEqual(venue_pass(["20", "27"], visit), {"20": "deferred: HTTP 429", "27": 12})
        self.assertEqual(attempts, ["20", "27"])

    def test_cas_retry_preserves_other_writer(self):
        class Adapter:
            def __init__(me):
                me.ledger, me.blob = deepcopy(self.ledger), "a"
            def read(me):
                return deepcopy(me.ledger), me.blob
            def write(me, updated, blob, _):
                self.assertEqual(me.blob, blob)
                if blob == "a":
                    me.ledger["other_writer"] = "kept"
                    me.blob = "b"
                    raise StaleSnapshot()
                me.ledger = updated
                return blob
        a = Adapter()
        transition = lambda ledger: with_lock(ledger, self.rid, self.post, self.update, self.now)
        self.assertEqual(optimistic(a, transition, "lock"), "b")
        self.assertEqual(a.ledger["other_writer"], "kept")
        self.assertIsNone(optimistic(a, transition, "lock"))
        self.assertEqual(a.ledger["races"][0], self.jra)

    def test_jra_and_unknown_fields_unchanged_in_all_phases(self):
        self.assertEqual(self.verified["races"][0], self.jra)
        self.assertEqual(self.verified["races"][1]["unknown"], {"keep": 1})
        self.assertEqual(self.verified["unknown"], True)
        self.assertNotIn("ticket_plan", self.ledger["races"][1])

    def test_start_time_is_not_receipt(self):
        late = {**self.receipt, "recorded_at": when(self.post).isoformat()}
        with self.assertRaises(ValueError):
            with_receipt(self.locked, self.rid, late, self.local, self.row)
        with self.assertRaises(ValueError):
            with_receipt(self.locked, self.rid, self.receipt, self.row, self.row)

    def test_no_settlement_without_receipt_or_full_official_refunds(self):
        with self.assertRaises(ValueError):
            settlement(self.locked, self.rid, "official", 1, [1, 2, 3], self.payouts)
        with self.assertRaises(ValueError):
            settlement(self.verified, self.rid, "official", 1, [1, 2, 3], {"wide:1-2": 210})

    def test_correction_append_and_idempotence(self):
        v1 = settlement(self.verified, self.rid, "official", 1, [1, 2, 3], self.payouts)
        self.assertIs(v1, settlement(v1, self.rid, "official", 1, [1, 2, 3], self.payouts))
        self.assertEqual(locate(v1, self.rid)[1]["paper_settlement"]["payout_yen"], 29900)
        revised = {**self.payouts, "wide:1-2": 220}
        with self.assertRaises(ValueError):
            settlement(v1, self.rid, "official", 1, [1, 2, 3], revised)
        v2 = settlement(v1, self.rid, "official", 2, [1, 2, 3], revised)
        self.assertEqual(v2["races"][:len(v1["races"])], v1["races"])
        self.assertEqual(locate(v2, self.rid)[1]["paper_settlement"]["payout_yen"], 30200)
        self.assertEqual(v2["races"][0], self.jra)
        with self.assertRaisesRegex(ValueError, "superseded"):
            settlement(v2, self.rid, "official", 3, [1,2,3], self.payouts)
        self.assertEqual(locate(v2, self.rid)[1]["result_version"],2)

    def test_intake_after_correction_preserves_versions(self):
        from .program import merge_program
        v1 = settlement(self.verified, self.rid, "official", 1, [1, 2, 3], self.payouts)
        v2 = settlement(v1,self.rid,"official",2,[1,2,3],{**self.payouts,"wide:1-2":220})
        fields = {"race_date":"2026-12-04","basho":"大井","race_number":8}
        for row in v2["races"][1:]:
            row.update(fields)
        next_day = dict(fields,stream_id="LOCAL",race_id="20261205-ohi-8r",race_date="2026-12-05")
        out, new = merge_program(v2,[{**self.local,**fields},next_day])
        self.assertEqual(out["races"][:-1],v2["races"])
        self.assertEqual(new,[next_day])
        corrupted = deepcopy(v2)
        corrupted["races"][-1]["result_version"] = 1
        with self.assertRaises(ValueError):
            merge_program(corrupted,[next_day])

    def test_resume_late_receipt_never_settles(self):
        # Simulates crash after Contents PUT and replay using the genuine late result.
        late = {**self.receipt, "recorded_at": (when(self.post) - timedelta(minutes=14,seconds=59)).isoformat()}
        with self.assertRaises(ValueError):
            with_receipt(self.locked,self.rid,late,self.local,self.row)
        with self.assertRaises(ValueError):
            settlement(self.locked,self.rid,"official",1,[1,2,3],self.payouts)

    def test_dead_heat_and_missing_history_fail_closed(self):
        with self.assertRaises(ValueError):
            settlement(self.verified, self.rid, "official", 1, [1, 2, 2], self.payouts)
        self.runners[1]["last5_top3"] = None
        with self.assertRaises(ValueError):
            build_plan(self.local, self.now, self.now.isoformat(), self.runners)
