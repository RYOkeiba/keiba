"""Synthetic, offline checks for PR #83 round 5."""
import argparse
import copy
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import backtest_batch as batch


def rows():
    records = []
    for i in range(65):
        day = (date(2024, 1, 1) + timedelta(days=i)).isoformat()
        records.append(dict(race_id=day, race_date=day, decision_time=day + "T09:00:00Z",
                            post_time=day + "T10:00:00Z", horses=[
                                dict(umaban=1, finish_position=1, market_prob=0.5),
                                dict(umaban=2, finish_position=2, market_prob=0.5)]))
    return records


def feature_rows(view, **extra):
    return [(h, dict(fetched_at=view["race_date"] + "T08:00:00Z", **extra))
            for h in view["horses"]]


def evaluate(records, cache, predictor, *, spec=None, expected=None, ledger=None):
    spec = spec or batch.frozen_split_spec(records, 1, 1, 1)
    return batch.evaluate_batch(spec, records, {"probe": predictor}, cache,
                                expected_sha256=expected or spec["sha256"],
                                correction_method="holm", lockbox_start="2025-01-01",
                                ledger_path=ledger)


def uniform(train, test, cache):
    return {(r["race_id"], h["umaban"]): 0.5 for r in test for h in r["horses"]}


def event_status(path):
    return [(row["event"], row["status"])
            for row in map(json.loads, path.read_text().splitlines())] if path.exists() else []


def expect(exc_type, fn):
    try:
        fn()
    except exc_type as exc:
        return str(exc)
    raise AssertionError(f"{exc_type.__name__} absent")


def controls():
    records = rows()
    cache = batch.build_feature_cache(records, feature_rows)
    cache["out-of-data", 1] = {"fetched_at": "2030-01-01T00:00:00Z"}
    calls = []

    def inspect(train, test, visible):
        assert len(test) == 1
        current = test[0]
        assert all(set(h) == {"umaban"} for h in current["horses"])
        train_ids = {row["race_id"] for row in train}
        assert current["race_id"] not in train_ids
        assert {key[0] for key in visible} == train_ids | {current["race_id"]}
        calls.append(current["race_id"])
        return uniform(train, test, visible)

    evaluate(list(reversed(records)), cache, inspect)
    assert calls == sorted(set(calls))
    print(f"same_window=hidden outside_cache=hidden test_scores=hidden train_ids=disjoint calls={len(calls)}")

    race = dict(records[0], decision_time="2024-01-01T09:00:00+09:00")
    def build(row, ts):
        return batch.build_feature_cache([row], lambda view: [
            (h, {"fetched_at": ts}) for h in view["horses"]])

    build(race, "2023-12-31T23:59:00Z")
    for name, row, ts in [
        ("late", race, "2024-01-01T01:00:00Z"),
        ("equal", race, "2024-01-01T00:00:00Z"),
        ("missing_decision", dict(race, decision_time=None), "2023-12-31T23:59:00Z"),
        ("missing_post", dict(race, post_time=None), "2023-12-31T23:59:00Z"),
        ("decision_after_post", dict(race, post_time="2023-12-31T23:59:00Z"), "2023-12-31T23:58:00Z"),
    ]:
        expect(batch.LeakError, lambda: build(row, ts))
        print(f"{name}=rejected")

    forged = copy.deepcopy(cache)
    forged[records[0]["race_id"], 1]["snapshot_time"] = "2030-01-01T00:00:00Z"
    expect(batch.LeakError, lambda: evaluate(records, forged, uniform))
    spec = batch.frozen_split_spec(records, 1, 1, 1)
    changed = copy.deepcopy(spec)
    changed["windows"][0]["test_end"] = "2024-03-02"
    changed["sha256"] = batch._sha({k: v for k, v in changed.items() if k != "sha256"})
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "run.jsonl"
        evaluate(records, cache, uniform, ledger=path)
        expect(ValueError, lambda: evaluate(records, cache, uniform, spec=changed,
                                            expected=spec["sha256"], ledger=path))
        def fail(*args):
            raise RuntimeError("predictor failed")
        expect(RuntimeError, lambda: evaluate(records, cache, fail, ledger=path))
        events = event_status(path)
        assert events == [("start", "running"), ("end", "completed"),
                          ("start", "running"), ("end", "failed"),
                          ("start", "running"), ("end", "failed")]
        entries = list(map(json.loads, path.read_text().splitlines()))
        assert all(a["run_id"] == b["run_id"] for a, b in zip(entries[::2], entries[1::2]))
    for field, val in [("finish_position", 2), ("market_prob", 0.6)]:
        modified = copy.deepcopy(records)
        modified[0]["horses"][0][field] = val
        expect(ValueError, lambda: evaluate(modified, cache, uniform, spec=spec))
    print("top_level_future=rejected rehashed_split=rejected scoring_changes=rejected lifecycle_pairs=3")


def train_cutoff():
    records = rows()
    earlier = records[29]
    current = records[30]
    current["decision_time"] = earlier["race_date"] + "T07:00:00Z"
    cache = batch.build_feature_cache(records, lambda view: [
        (h, {"fetched_at": "2024-01-29T07:00:00Z"})
        for h in view["horses"]] if view["race_id"] == current["race_id"] else feature_rows(view))
    observed = {}

    def inspect(train, test, visible):
        if test[0]["race_id"] == current["race_id"]:
            row = next(r for r in train if r["race_id"] == earlier["race_id"])
            observed.update(post=row["post_time"], finish=row["horses"][0]["finish_position"],
                            market=row["horses"][0]["market_prob"],
                            fetched=visible[(earlier["race_id"], 1)]["fetched_at"])
        return uniform(train, test, visible)

    evaluate(records, cache, inspect)
    assert observed["fetched"] > current["decision_time"] and observed["post"] > current["decision_time"]
    print(f"future_train=Observed cutoff={current['decision_time']} "
          f"feature={observed['fetched']} post={observed['post']} "
          f"finish={observed['finish']} market={observed['market']}")


def late_output():
    records = rows()
    cache = batch.build_feature_cache(records, feature_rows)
    previous = records[30]["race_id"]
    later = records[31]["race_id"]

    def overwrite(train, test, visible):
        out = uniform(train, test, visible)
        if test[0]["race_id"] == later:
            out.update({(previous, 1): 0.9, (previous, 2): 0.1})
        return out

    baseline = evaluate(records, cache, uniform)["results"]["probe"][0]["stats"]
    actual = evaluate(records, cache, overwrite)["results"]["probe"][0]["stats"]
    before, after = (s["mean_diff_model_minus_market"] for s in (baseline, actual))
    assert before == 0 and after < 0
    print(f"late_output=Observed earlier={previous} later={later} mean_delta_before={before} mean_delta_after={after}")


def provenance():
    records = rows()
    original = records[31]
    external_rows = {r["race_id"]: r for r in records}
    future = records[32]
    accessed_after_cutoff = []
    cache = batch.build_feature_cache(records, lambda view: feature_rows(
        view, label=external_rows[view["race_id"]]["horses"][0]["finish_position"],
        quote=external_rows[view["race_id"]]["horses"][0]["market_prob"],
        details={"snapshot_time": future["post_time"]}))

    def fit_from_closure(train, test, visible):
        row = external_rows[test[0]["race_id"]]
        winner = next(h["umaban"] for h in row["horses"] if h["finish_position"] == 1)
        values = visible[row["race_id"], 1]
        if row["race_id"] == original["race_id"]:
            assert values["label"] == winner and values["quote"] == 0.5
            later_row = external_rows[future["race_id"]]
            assert values["details"]["snapshot_time"] == later_row["post_time"] > row["decision_time"]
            accessed_after_cutoff.append(later_row["horses"][0]["finish_position"])
        return {(row["race_id"], u): 0.95 if u == winner else 0.05 for u in (1, 2)}

    control = evaluate(records, cache, fit_from_closure)["results"]["probe"][0]["stats"]
    assert control["satisfied"] and accessed_after_cutoff == [1]
    print(f"callback_provenance=Observed winner_and_market_in_cache=1 nested_future=1 "
          f"later_finish_read={accessed_after_cutoff[0]} closure_score_satisfied={control['satisfied']}")


def fingerprint():
    records = rows()
    cache = batch.build_feature_cache(records, feature_rows)
    spec = batch.frozen_split_spec(records, 1, 1, 1)
    modified = copy.deepcopy(records)
    modified[30]["decision_time"] = modified[30]["race_date"] + "T09:10:00Z"
    modified[30]["post_time"] = modified[30]["race_date"] + "T10:10:00Z"
    assert batch.data_fingerprint(records) == batch.data_fingerprint(modified)
    evaluate(modified, cache, uniform, spec=spec)
    print(f"changed_cutoffs=accepted unchanged_spec={spec['sha256']}")


def ledger_gap():
    records = rows()
    cache = batch.build_feature_cache(records, feature_rows)
    cache[records[0]["race_id"], 1]["snapshot_time"] = datetime.fromisoformat("2024-01-01T07:00:00+00:00")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "run.jsonl"
        expect(TypeError, lambda: evaluate(records, cache, uniform, ledger=path))
        assert event_status(path) == []
        print("pre_start_fingerprint_failure=unlogged ledger_rows=0")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    checks = {fn.__name__: fn for fn in (controls, train_cutoff, late_output, provenance, fingerprint, ledger_gap)}
    parser = argparse.ArgumentParser()
    parser.add_argument("check", choices=checks)
    checks[parser.parse_args().check]()
