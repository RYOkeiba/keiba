import json
import unittest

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
