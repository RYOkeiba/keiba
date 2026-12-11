"""Export only structurally valid, exact LOCAL receipt witnesses into the display bridge."""

import argparse
import json
from pathlib import Path
import re

from .lifecycle import SHA, digest, eligible, native_attribution, when


def exported(ledger, manifest):
    if manifest.get("version") != 1 or not isinstance(manifest.get("races"),dict):
        raise ValueError("invalid LOCAL witness manifest schema")
    trusted = {}
    for row in ledger.get("races", []):
        if row.get("stream_id") != "LOCAL" or row.get("lock_verification") != "verified":
            continue
        race_id = row.get("race_id")
        evidence = manifest["races"].get(race_id)
        if not isinstance(evidence, dict):
            continue
        receipt = row.get("lock_receipt")
        plan = row.get("ticket_plan")
        try:
            if (not isinstance(receipt,dict) or not isinstance(plan,dict)
                    or evidence != {"ticket_plan":plan,"post_time":row["post_time"],"lock_receipt":receipt}
                    or receipt["source"] != "github_api_commit" or not native_attribution(receipt) or not SHA.fullmatch(receipt["commit"])
                    or not SHA.fullmatch(receipt["parent"]) or receipt["commit"] == receipt["parent"]
                    or not all(re.fullmatch(r"[1-9]\d*",receipt[k]) for k in ("run_id","run_attempt"))
                    or plan["actions"] != {k:receipt[k] for k in ("run_id","run_attempt")}
                    or receipt["plan_sha256"] != digest(plan)
                    or not when(receipt["run_started_at"]) <= when(receipt["recorded_at"])
                    or not when(plan["locked_at"]) <= when(receipt["recorded_at"])
                    or not eligible(row["post_time"],when(receipt["recorded_at"]))
                    or row.get("actual_post_time") and when(receipt["recorded_at"]) >= when(row["actual_post_time"])):
                continue
        except (KeyError,TypeError,ValueError):
            continue
        trusted[race_id] = evidence
    return {"version":1,"races":trusted}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--public", type=Path, default=Path("monitor/public"))
    opts = parser.parse_args()
    path = opts.public / "local_cycle_receipts_validated.json"
    path.unlink(missing_ok=True)
    ledger = json.loads((opts.public/"local_races.json").read_text(encoding="utf-8"))
    src = opts.public/"local_cycle_receipts.json"
    manifest = json.loads(src.read_text(encoding="utf-8")) if src.exists() else {"version":1,"races":{}}
    out = exported(ledger,manifest)
    path.write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"LOCAL receipt witnesses released: {len(out['races'])}")


if __name__ == "__main__":
    main()
