import json
import os
import tempfile
import unittest
from pathlib import Path

from issue_change import render


class IssueChangeTest(unittest.TestCase):
    def test_dashboard(self):
        path, data = render(10, '{"status":"UNAVAILABLE","label":"準備中"}')
        self.assertEqual(str(path), "monitor/src/components/alpha-labels.json")
        self.assertEqual(data["UNAVAILABLE"], "準備中")

    def test_proposal(self):
        values = [.13, .14, .15, .16, .17, .18]
        path, data = render(10, json.dumps({"thresholds": values}))
        self.assertEqual(str(path), "ml_pipeline/alpha_factory/proposals/issue-10.json")
        self.assertEqual(data["threshold_batches"], [values])

    def test_ledger_overlap(self):
        record = {"hypothesis_id": "AF-TEST-LEDGER", "status": "killed",
                  "signature": {"thresholds": [.3, .31, .32, .33, .34, .35]}}
        proposal = {"hypothesis_id": "AF-TEST-PROP", "status": "proposed",
                    "signature": {"thresholds": [.4, .41, .42, .43, .44, .45]}}
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "experiments.jsonl"
            ledger.write_text("\n".join(
                json.dumps(r) for r in (record, proposal)) + "\n")
            os.environ["ALPHA_LEDGER_PATH"] = str(ledger)
            try:
                # Consumed (killed) ledger thresholds are rejected.
                with self.assertRaises(ValueError):
                    render(10, json.dumps(
                        {"thresholds": [.3, .5, .51, .52, .53, .54]}))
                # A still-proposed ledger record may be staged.
                path, data = render(10, json.dumps(
                    {"thresholds": [.4, .41, .42, .43, .44, .45]}))
                self.assertEqual(data["threshold_batches"],
                                 [[.4, .41, .42, .43, .44, .45]])
            finally:
                del os.environ["ALPHA_LEDGER_PATH"]

    def test_guard(self):
        for value in [{"path": "scripts/test"}, {"thresholds": [0] * 6},
                      {"thresholds": [0, .14, .15, .16, .17, .18]},
                      {"status": "UNAVAILABLE", "label": "a\nb"}]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                render(10, json.dumps(value))
        with self.assertRaises(ValueError):
            render("../scripts", "{}")


if __name__ == "__main__":
    unittest.main()
