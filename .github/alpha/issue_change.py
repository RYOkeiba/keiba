"""Interpret the labelled issue as data. Never execute its contents."""
import json
import os
import unicodedata
from pathlib import Path


def render(number, body):
    if not str(number).isascii() or not str(number).isdigit() or len(body) > 4096:
        raise ValueError("invalid issue")
    request = json.loads(body)
    if set(request) == {"status", "label"}:
        path = Path("monitor/src/components/alpha-labels.json")
        labels = json.loads(path.read_text())
        label = request["label"]
        if request["status"] not in labels or not isinstance(label, str) or not 1 <= len(label.strip()) <= 40:
            raise ValueError("unknown status or invalid display label")
        if any(unicodedata.category(c).startswith("C") for c in label):
            raise ValueError("control character in label")
        labels[request["status"]] = label.strip()
        return path, labels
    if set(request) == {"thresholds"}:
        values = request["thresholds"]
        if not isinstance(values, list) or len(values) != 6 or not all(
            type(x) in (float, int) and 0 <= x <= 1 for x in values
        ) or len(set(values)) != 6:
            raise ValueError("expected six unique thresholds in [0, 1]")
        active = json.loads(Path("ml_pipeline/alpha_factory/hypotheses.json").read_text())
        if any(x in batch for x in values for batch in active["threshold_batches"]):
            raise ValueError("overlap with preregistered batch")
        return Path(f"ml_pipeline/alpha_factory/proposals/issue-{number}.json"), {
            "filters": active["filters"], "rules": active["rules"], "threshold_batches": [sorted(values)]
        }
    raise ValueError("unsupported schema; see alpha issue instructions")


if __name__ == "__main__":
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    path, data = render(event["issue"]["number"], event["issue"]["body"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"path={path}", file=out)
