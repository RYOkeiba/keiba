from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import generation_summary as g

BASE = datetime(2027, 1, 1, tzinfo=timezone.utc)


def at(minutes):
    return (BASE + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def fixture(count=101, edge_tie=False, winner="1"):
    env = {
        "schema": 1, "policy_id": g.POLICY, "policy_sha256": g.POLICY_SHA256,
        "registration_commit": "a" * 40, "registration_recorded_at": at(0), "windows": [],
    }
    window = {
        "stream_id": "LOCAL", "generation": 1, "candidate_id": "test1", "run_id": "10.1",
        "candidate_registration_commit": "e" * 40, "candidate_registration_recorded_at": at(1),
        "source_commit": "c" * 40, "evaluated_at": at(9999), "selected": [], "eligible_inventory": [],
    }
    env["windows"].append(window)
    for i in range(count):
        post = 40 + (100 if edge_tie and i == 101 else i) * 10
        row = {
            "race_id": f"test-{i:04d}", "post_time": at(post), "prestart_features_sha256": "7" * 64,
            "market": {"1": 0.5, "2": 0.5}, "candidate": {"1": 0.67, "2": 0.33},
        }
        digest = g.sha256(g.canonical({**row, "policy_id": g.POLICY, "stream_id": "LOCAL",
                                       "generation": 1, "candidate_id": "test1"}).encode())
        row.update(winner=winner, snapshot_recorded_at=at(post - 20), result_recorded_at=at(post + 2),
                   snapshot_commit="a" * 40, result_commit="b" * 40, forecast_sha256=digest,
                   do_not_publish="private text")
        row["paper"] = {"stake_yen": 100, "payout_yen": i, "result_commit": row["result_commit"],
                        "settlement_commit": "d" * 40, "forecast_sha256": digest}
        window["eligible_inventory"].append({k: row[k] for k in ("race_id", "post_time")})
        window["selected"].append(row)
    return env


class SummaryTest(unittest.TestCase):
    def test_no_envelope(self):
        self.assertEqual(g.produce(None)["records"], [])

    def test_no_registered_snapshots(self):
        r = g.produce(fixture(0))["records"][0]
        self.assertEqual(r["reason"], "no_registered_prestart_feature_snapshot")
        self.assertIsNone(r["candidate_log_loss"])
        self.assertIsNone(r["paper_payout_yen"])

    def test_minimum(self):
        r = g.produce(fixture(100))["records"][0]
        self.assertEqual((r["status"], r["n_races"]), ("held", 100))
        self.assertIsNone(r["candidate_log_loss"])

    def test_tie_and_privacy(self):
        y = g.produce(fixture(102, True))
        r = y["records"][0]
        self.assertEqual((r["status"], r["n_races"]), ("candidate", 102))
        self.assertLess(r["candidate_log_loss"], r["market_log_loss"])
        self.assertEqual(r["paper_stake_yen"], 10_200)
        self.assertEqual(r["paper_payout_yen"], sum(range(102)))
        self.assertFalse(y["production_promotion"])
        self.assertNotIn("private text", g.canonical(y))
        self.assertNotIn("test-0000", g.canonical(y))

    def test_rejected_still_has_both_metrics(self):
        r = g.produce(fixture(winner="2"))["records"][0]
        self.assertEqual(r["status"], "rejected")
        self.assertGreater(r["candidate_log_loss"], r["market_log_loss"])
        self.assertIsNotNone(r["paper_payout_yen"])

    def test_endpoint_cut_and_stale_scores_rejected(self):
        x = fixture(102, True)
        x["windows"][0]["selected"].pop()
        with self.assertRaises(ValueError):
            g.produce(x)
        x = fixture()
        x["windows"][0]["selected"][0]["snapshot_recorded_at"] = at(40)
        with self.assertRaises(ValueError):
            g.produce(x)

    def test_candidate_registration_and_feature_proof(self):
        x = fixture()
        x["windows"][0]["candidate_registration_recorded_at"] = at(35)
        with self.assertRaises(ValueError):
            g.produce(x)
        x = fixture()
        x["windows"][0]["selected"][0]["prestart_features_sha256"] = "8" * 64
        with self.assertRaises(ValueError):
            g.produce(x)

    def test_missing_paper_is_not_zero(self):
        x = fixture()
        del x["windows"][0]["selected"][0]["paper"]
        r = g.produce(x)["records"][0]
        self.assertEqual(r["status"], "candidate")
        self.assertIsNone(r["paper_payout_yen"])

    def test_tamper_and_reuse_closed(self):
        x = fixture()
        x["windows"][0]["selected"][0]["candidate"] = {"1": 0.7, "2": 0.3}
        with self.assertRaises(ValueError):
            g.produce(x)
        x = fixture()
        duplicate = deepcopy(x["windows"][0])
        duplicate["run_id"] = "11.1"
        x["windows"].append(duplicate)
        with self.assertRaises(ValueError):
            g.produce(x)

    def test_cli_pinned_envelope(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "source.json"
            raw = g.canonical(fixture(winner="2")).encode()
            path.write_bytes(raw)
            cli = [sys.executable, g.__file__, "--envelope", str(path), "--expected-sha256"]
            ok = subprocess.run([*cli, g.sha256(raw)], check=True, capture_output=True)
            self.assertEqual(json.loads(ok.stdout)["records"][0]["status"], "rejected")
            bad = subprocess.run([*cli, "f" * 64], capture_output=True)
            self.assertEqual((bad.returncode, bad.stdout), (1, b""))


if __name__ == "__main__":
    unittest.main()
