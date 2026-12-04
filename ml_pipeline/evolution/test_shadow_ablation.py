import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from generation_summary import canonical, sha256
import shadow_ablation as a

IDS = ("fixture-policy", "LOCAL", "fixture-model", "fixture-feature", "remove-only-v1")


def row(race_id="r1", venue_code="A", distance_m=1400, condition_code="heavy", winner="1"):
    r = {
        "race_id": race_id, "stream_id": IDS[1], "venue_code": venue_code, "distance_m": distance_m,
        "condition_code": condition_code, "feature_manifest_sha256": "a" * 64,
        "full_input_sha256": "b" * 64, "ablated_input_sha256": "c" * 64,
        "locked_at": "2027-02-02T08:00:00Z", "post_time": "2027-02-02T08:45:00Z",
        "result_at": "2027-02-02T08:55:00Z", "lock_commit": "a" * 40, "official_result_commit": "b" * 40,
        "full_scores": {"1": 0.75, "2": 0.25}, "without_feature_scores": {"1": 0.5, "2": 0.5},
        "winner": winner,
    }
    r["forecast_sha256"] = a.immutable_digest(r, *IDS)
    return r


def fixture(*rows):
    return {"schema": 1, "policy": {
        **dict(zip(("policy_id", "stream_id", "model_id", "feature_id", "protocol_id"), IDS)),
        "registered_at": "2027-02-02T00:00:00Z", "end_at": "2027-03-01T00:00:00Z",
        "registration_commit": "d" * 40,
        "dimensions": {
            "venue": {"minimum_scored": 2, "cohorts": ["A", "B"]},
            "distance": {"minimum_scored": 1, "cohorts": [
                {"id": "short", "minimum_m": 1000, "maximum_m": 1400},
                {"id": "mid", "minimum_m": 1401, "maximum_m": 2100},
            ]},
            "condition": {"minimum_scored": 1, "cohorts": ["dry", "heavy"]},
        }}, "rows": list(rows)}


class TestAblation(unittest.TestCase):
    def test_pair_sign_and_no_selection(self):
        a1, a2 = row(), row("r2", winner="2")
        result = a.assess(fixture(a1, a2))
        self.assertGreater(result["race_audit"][0]["incremental_value"], 0)
        self.assertLess(result["race_audit"][1]["incremental_value"], 0)
        self.assertIsNone(result["recommendation"])
        self.assertFalse(result["production_promotion"])

    def test_scored_unscored_and_zero_coverage(self):
        missing = row("r2", condition_code="dry")
        missing["upstream_gap"] = "missing_official_result"
        x = a.assess(fixture(row(), missing, row("r3", "unknown", 1001, "dry")))
        by = {(r["dimension"], r["cohort_id"]): r for r in x["cohorts"]}
        self.assertEqual((x["n_expected"], x["n_scored"], x["n_unscored"]), (3, 2, 1))
        self.assertEqual(x["race_audit"][1]["reason"], "missing_official_result")
        self.assertEqual(by["venue", "A"]["coverage"], "below_minimum")
        self.assertEqual(by["venue", "B"]["n_scored"], 0)
        self.assertEqual(by["venue", None]["coverage"], "unclassified")
        self.assertEqual(by["distance", "short"]["coverage"], "minimum_met")
        self.assertEqual(by["condition", "dry"]["n_expected"], 2)
        self.assertIsNone(by["distance", "short"]["recommendation"])

    def test_close_on_untimely_or_mismatched_details(self):
        r1 = row()
        r1["locked_at"] = r1["post_time"]
        r2 = row("r2")
        r2["feature_manifest_sha256"] = "f" * 64
        r3 = row("r3")
        r3["without_feature_scores"] = {"1": 0.5, "3": 0.5}
        r3["forecast_sha256"] = a.immutable_digest(r3, *IDS)
        rr = a.assess(fixture(r1, r2, r3))["race_audit"]
        self.assertEqual(["unverified_timing", "unverified_pair_evidence", "invalid_pair"],
                         [r["reason"] for r in rr])
        self.assertTrue(all(r["status"]=="unscored" for r in rr))

    def test_missing_threshold_overlap_and_duplicate_closed(self):
        x = fixture()
        x["policy"]["dimensions"]["venue"].pop("minimum_scored")
        with self.assertRaises(KeyError):
            a.assess(x)
        x = fixture()
        x["policy"]["dimensions"]["distance"]["cohorts"][1]["minimum_m"] = 1400
        with self.assertRaises(ValueError):
            a.assess(x)
        with self.assertRaises(ValueError):
            a.assess(fixture(row(), row()))

    def test_isolates_stream_and_drops_raw_fields(self):
        r = row()
        r["stream_id"] = "JRA"
        with self.assertRaises(ValueError):
            a.assess(fixture(r))
        result = canonical(a.assess(fixture(row())))
        self.assertNotIn("full_scores", result)
        self.assertNotIn("feature_manifest", result)
        self.assertNotIn("official_result_commit", result)

    def test_empty_and_missing_stay_unscored(self):
        x = a.assess(fixture())
        self.assertEqual((x["n_expected"], x["n_scored"], x["n_unscored"]), (0, 0, 0))
        self.assertTrue(all(r["mean_incremental_value"] is None for r in x["cohorts"]))
        r = row()
        del r["locked_at"]
        self.assertEqual(a.assess(fixture(r))["race_audit"][0]["reason"], "incomplete_pair_fields")

    def test_cli_envelope_digest(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "fixture.json"
            raw = canonical(fixture(row())).encode()
            path.write_bytes(raw)
            cmd = [sys.executable, a.__file__, "--envelope", str(path), "--expected-sha256"]
            good = subprocess.run(cmd + [sha256(raw)], check=True, capture_output=True)
            self.assertEqual(json.loads(good.stdout)["n_scored"], 1)
            bad = subprocess.run(cmd + ["f"*64], capture_output=True)
            self.assertEqual((bad.returncode, bad.stdout), (1, b""))


if __name__ == "__main__":
    unittest.main()
