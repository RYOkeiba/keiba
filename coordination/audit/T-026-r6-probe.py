"""Synthetic probes for PR #83@9c5b2da; run with target ml_pipeline on PYTHONPATH."""
import argparse
import copy
import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import backtest_batch as b


def fixture(n=65):
    rows = []
    for i in range(n):
        day = (date(2024, 1, 1) + timedelta(days=i)).isoformat()
        rows.append(dict(race_id=day, race_date=day, decision_time=day + "T09:00Z",
                         post_time=day + "T10:00Z", horses=[
                             dict(umaban=1, finish_position=1, market_prob=0.5),
                             dict(umaban=2, finish_position=2, market_prob=0.5)]))
    return rows


def features(view):
    return [(h, {"source": "snapshot", "fetched_at": view["race_date"] + "T08:00Z"})
            for h in view["horses"]]


def uniform(train, test, cache):
    return {(r["race_id"], h["umaban"]): 0.5 for r in test for h in r["horses"]}


def evaluate(rows, predictor=uniform, cache=None, ledger=None, hypotheses=None, lockbox="2025-01-01"):
    spec = b.frozen_split_spec(rows, 1, 1, 1)
    if cache is None:
        cache = b.build_feature_cache(rows, features)
    return b.evaluate_batch(spec, rows, {"probe": predictor} if hypotheses is None else hypotheses,
                            cache, expected_sha256=spec["sha256"], correction_method="holm",
                            lockbox_start=lockbox, ledger_path=ledger)


def outcome(label, fn):
    try:
        value = fn()
    except BaseException as exc:
        print(f"{label}={type(exc).__name__}")
    else:
        print(f"{label}=accepted" + (f" {value}" if value is not None else ""))


def output():
    rows = fixture()

    def run(label, change):
        outcome(label, lambda: evaluate(rows, lambda tr, te, ca: change(uniform(tr, te, ca))) and None)

    run("bool_prob", lambda d: dict.fromkeys(d, True))
    run("str_prob", lambda d: dict.fromkeys(d, "0.5"))
    run("nan_prob", lambda d: dict.fromkeys(d, float("nan")))
    run("set_return", set)
    run("none_return", lambda d: None)
    run("float_key", lambda d: {(r, float(h)): p for (r, h), p in d.items()})
    run("bool_key", lambda d: {(r, True if h == 1 else h): p for (r, h), p in d.items()})
    run("mixed_extra_keys", lambda d: {**d, "extra": 0.5, 7: 0.5})


def times():
    r = fixture(1)[0]
    cutoff = b._utc(r["post_time"]) + timedelta(minutes=1)
    for label, value in (
        ("absent", None), ("empty", ""), ("pre_post", r["race_date"] + "T08:00Z"),
        ("future", r["race_date"] + "T11:00Z"), ("naive", r["race_date"] + "T10:00"),
    ):
        row = dict(r, result_time=value) if value is not None else r
        outcome(label, lambda: f"train_count={len(b.train_known_before([row], cutoff))}")
    early = dict(r, result_time=r["race_date"] + "T08:00Z")
    print(f"pre_post_before_cutoff_train_count={len(b.train_known_before([early], b._utc(r['decision_time'])))}")


def provenance():
    rows = fixture()
    by_id = {row["race_id"]: row for row in rows}

    def mixed(view):
        winner = next(h["umaban"] for h in by_id[view["race_id"]]["horses"] if h["finish_position"] == 1)
        return [(h, {**f, "source": "arena_feed", "signal": h["umaban"] == winner})
                for h, f in features(view)]

    def consume(train, test, cache):
        return {k: 0.95 if cache[k]["signal"] else 0.05 for k in uniform(train, test, cache)}

    actual = evaluate(rows, consume, b.build_feature_cache(rows, mixed))
    print("disguised_source_delta=" + str(actual["results"]["probe"][0]["stats"]["mean_diff_model_minus_market"]))


def fingerprint():
    rows = fixture()
    baseline = b.data_fingerprint(rows)
    variants = {}
    for name in ("race_date", "result_time", "horse_add", "horse_remove", "horse_aux"):
        variants[name] = copy.deepcopy(rows)
    variants["race_date"][35]["race_date"] = "2023-12-31"
    variants["result_time"][35]["result_time"] = "2024-02-05T11:00Z"
    variants["horse_add"][35]["horses"].append(dict(umaban=3, finish_position=3, market_prob=0.1))
    variants["horse_remove"][35]["horses"].pop()
    variants["horse_aux"][0]["horses"][0]["aux_signal"] = 1
    for name, data in variants.items():
        print(f"{name}_fingerprint_changed={b.data_fingerprint(data) != baseline}")
    outcome("fresh_spec_inconsistent_date", lambda: evaluate(variants["race_date"]) and None)
    original = b.frozen_split_spec(rows, 1, 1, 1)
    changed = variants["horse_aux"]
    outcome("same_spec_changed_train_aux", lambda: b.evaluate_batch(
        original, changed, {"probe": uniform}, b.build_feature_cache(changed, features),
        expected_sha256=original["sha256"], correction_method="holm",
        lockbox_start="2025-01-01", ledger_path=None) and None)


def ledger():
    rows = fixture()
    with TemporaryDirectory() as tmp:
        for name, kwargs in (
            ("mixed_hypothesis_keys", {"hypotheses": {"p": uniform, 3: uniform}}),
            ("cache_serialization", {"cache": {("x", 1): {"value": object()}}}),
            ("bad_probability", {"predictor": lambda *args: {k: "0.5" for k in uniform(*args)}}),
            ("interrupt", {"predictor": lambda *_: (_ for _ in ()).throw(KeyboardInterrupt())}),
            ("valid", {}),
        ):
            path = Path(tmp) / name
            outcome(name, lambda: evaluate(rows, ledger=path, **kwargs) and None)
            events = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
            print(f"{name}_events={[record['status'] for record in events]} "
                  f"end_cache_sha={bool(events and 'feature_cache_sha256' in events[-1])}")


def selftest_guard():
    def raises(exc):
        def run():
            raise exc
        return run
    outcome("wrong_exception", lambda: b._expect(b.LeakError, raises(TypeError("wrong")), "token"))
    outcome("wrong_message", lambda: b._expect(b.LeakError, raises(b.LeakError("wrong")), "token"))
    outcome("no_exception", lambda: b._expect(b.LeakError, lambda: None))
    outcome("right_exception", lambda: b._expect(b.LeakError, raises(b.LeakError("token")), "token"))


if __name__ == "__main__":
    cases = {fn.__name__: fn for fn in (output, times, provenance, fingerprint, ledger, selftest_guard)}
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=cases)
    cases[parser.parse_args().case]()
