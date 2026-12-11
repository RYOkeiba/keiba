"""Run with PYTHONPATH=ml_pipeline against e537eb6."""
if not __debug__:
    raise SystemExit("Assertions required: disable Python optimization")

from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json

import backtest_batch as bt

records = []
cache = {}
boundary = "2025-01-01"
for i in range(95):
    day = (date(2024, 1, 1) + timedelta(days=i)).isoformat()
    rid = f"r{i:03}"
    horses = [{"umaban": n, "finish_position": n, "market_prob": p}
              for n, p in [(1, .7), (2, .3)]]
    records.append(dict(race_id=rid, race_date=day, horses=horses,
                        decision_time=day+"T09:00:00Z", post_time=day+"T10:00:00Z",
                        result_time=day+"T11:00:00Z"))
    for n, p in [(1, .6), (2, .4)]:
        cache[rid, n] = dict(source="snap", fetched_at=day+"T08:00:00Z", p=p)


def freeze(rows, **kwargs):
    return bt.frozen_split_spec(rows, 1, 1, 1, allowed_features={"snap": ["p"]},
                                lockbox_start=boundary, **kwargs)



trace = []


def predict(train, views, features):
    view, = views
    rid = view["race_id"]
    assert all(set(h) == {"umaban"} for h in view["horses"])
    values = { (rid, h["umaban"]): features[rid, h["umaban"]]["p"] for h in view["horses"]}
    trace.append((rid, values.copy()))
    return values


family = {h: bt.hypothesis_definition_sha(predict) for h in ["A","B"]}
spec = freeze(records, hypothesis_family=family, correction_method="holm")

def run(rows=records, split=spec, fc=cache, expected=None, lb=boundary, ledger=None, models=None):
    return bt.evaluate_batch(split, rows, models or {"A": predict, "B": predict}, fc,
                             expected_sha256=expected or split["sha256"], correction_method="holm", mode="selftest",
                             lockbox_start=lb, ledger_path=ledger)


def rejects(fn, kind, message):
    try:
        fn()
    except kind as exc:
        assert message in str(exc), str(exc)
        return
    raise AssertionError("expected rejection")


with TemporaryDirectory() as tmp:
    log = Path(tmp) / "runs.jsonl"
    original = run(ledger=log)["results"]
    first = trace.copy()
    assert first
    # Change each scoring field independently, only for the last evaluated race.
    for key in ["finish_position", "market_prob"]:
        rows = deepcopy(records)
        horses = next(r["horses"] for r in rows if r["race_id"] == first[-1][0])
        horses[0][key], horses[1][key] = horses[1][key], horses[0][key]
        trace.clear()
        assert run(rows, freeze(rows,hypothesis_family=family,correction_method="holm"))["results"] != original and trace == first
    trace.clear()
    future = deepcopy(cache)
    future["r040", 1]["fetched_at"] = records[41]["decision_time"]
    rejects(lambda: run(fc=future), bt.LeakError, "判断時刻")
    tamper = deepcopy(spec)
    tamper["windows"][0]["train_end"] = "2024-02-02"
    tamper.pop("sha256")
    tamper["sha256"] = hashlib.sha256(json.dumps(tamper, ensure_ascii=False, sort_keys=True,
                                                separators=(",", ":")).encode()).hexdigest()
    rejects(lambda: run(split=tamper, expected=spec["sha256"]), ValueError, "期待ハッシュ")
    rejects(lambda: run(lb="2026-01-01"), ValueError, "不一致")
    overlap = bt.frozen_split_spec(records, 1, 1, 1, allowed_features={"snap":["p"]},
                                   lockbox_start="2024-02-01",hypothesis_family=family,correction_method="holm")
    rejects(lambda: run(split=overlap, lb=overlap["lockbox_start"]), bt.LeakError, "Lockbox")
    rejects(lambda: freeze(records, allow_post_time_as_result_proxy="false"), TypeError, "bool")
    assert not trace
    for _ in range(2):
        def fail_after_one(train, views, features):
            if trace:
                raise RuntimeError("fixture interruption")
            return predict(train, views, features)
        trace.clear()
        rejects(lambda: run(split=freeze(records,hypothesis_family={"A":bt.hypothesis_definition_sha(fail_after_one)},correction_method="holm"),ledger=log, models={"A":fail_after_one}), RuntimeError, "fixture interruption")
    assert run(ledger=log)["results"] == original
    data = bt.load_runs(log)
    assert len(data) == 8
    for start, end in zip(data[::2], data[1::2]):
        assert (start["event"],end["event"]) == ("start","end") and start["run_id"] == end["run_id"]
    def stable(row):
        return {k:v for k,v in row.items() if k not in {"run_id","started_at","ended_at"}}
    assert stable(data[1]) == stable(data[7]) and stable(data[3]) == stable(data[5])
    statuses = [r["status"] for r in data[1::2]]
    assert statuses == ["completed", "failed", "failed", "completed"], statuses
    assert len({r["run_id"] for r in data[::2]}) == 4
    assert len(first) == 130
    assert data[1]["family_size"] == 2 and data[1]["correction_method"] == "holm"
    print("family",data[1]["family_size"],"method",data[1]["correction_method"],
          "window stats",sorted(original["A"][0]["stats"]))

    rejects(lambda: run(models={"A":predict}), ValueError, "仮説族")
    stats=[w["stats"] for windows in original.values() for w in windows if w["stats"]]
    ordered=sorted(stats,key=lambda w:w["p_one_sided"])
    assert set(original) == {"A", "B"} and all(len(v) == 3 for v in original.values())
    assert len(ordered) == 6
    adjusted=0
    for i,w in enumerate(ordered):
        adjusted=max(adjusted,min(1,(len(ordered)-i)*w["p_one_sided"]))
        assert w["holm_family_size"]==len(ordered) and abs(w["p_holm"]-adjusted)<1e-12
        assert not w["promotion_pass"]
    print("Holm entries",len(ordered))
    print("PASS traces", len(first), "ledger", statuses)
