"""Independent synthetic checks. PYTHONPATH=target/ml_pipeline python3 this_file CASE."""
import argparse
import copy
import json
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import backtest_batch as b


def fixture():
    rows = []
    for i in range(65):
        day = (date(2024, 1, 1) + timedelta(days=i)).isoformat()
        rows.append(dict(race_id=day, race_date=day, decision_time=day + "T09:00Z",
                         post_time=day + "T10:00Z", horses=[
                             dict(umaban=1, finish_position=1, market_prob=0.5),
                             dict(umaban=2, finish_position=2, market_prob=0.5)]))
    return rows


def feature(view):
    return [(h, {"source": "snapshot", "fetched_at": view["race_date"] + "T08:00Z"})
            for h in view["horses"]]


def uniform(train, test, cache):
    return {(r["race_id"], h["umaban"]): 0.5 for r in test for h in r["horses"]}


def freeze(rows):
    return b.frozen_split_spec(rows, 1, 1, 1, allowed_features={"snapshot": []})


def run(rows, pred=uniform, *, spec=None, cache=None, ledger=None, **extra):
    if spec is None:
        spec = freeze(rows)
    if cache is None:
        cache = b.build_feature_cache(rows, feature)
    return b.evaluate_batch(spec, rows, extra.get("hypotheses", {"probe": pred}), cache,
                            expected_sha256=spec["sha256"], correction_method="holm",
                            lockbox_start="2025-01-01", ledger_path=ledger)


def outcome(label, operation):
    try:
        value = operation()
    except BaseException as exc:
        print(f"{label}={type(exc).__name__}")
    else:
        print(f"{label}={value if value is not None else 'accepted'}")


def delta(result):
    return result["results"]["probe"][0]["stats"]["mean_diff_model_minus_market"]


def output():
    class Text(str):
        pass
    class Int(int):
        pass
    class HideItems(dict):
        def items(self):
            return ()

    rows = fixture()
    for name, value in [("decimal", Decimal("0.5")), ("huge_int", 10 ** 1000),
                        ("negative_zero", -0.0), ("infinity", float("inf")),
                        ("int_subclass_probability", Int(1))]:
        outcome(name, lambda: run(rows, lambda *a: dict.fromkeys(uniform(*a), value)) and None)
    try:
        import numpy as np
    except ImportError:
        print("numpy=unavailable")
    else:
        for typ in (np.float64, np.float32, np.int64, np.bool_):
            outcome(typ.__name__, lambda: run(rows, lambda *a: dict.fromkeys(uniform(*a), typ(1))) and None)
    outcome("str_subclass_key", lambda: run(rows, lambda *a: {
        (Text(r), h): p for (r, h), p in uniform(*a).items()}) and None)
    outcome("int_subclass_key", lambda: run(rows, lambda *a: {
        (r, Int(h)): p for (r, h), p in uniform(*a).items()}) and None)
    outcome("dict_subclass_hidden_items", lambda: delta(run(rows, lambda *a: HideItems(
        {k: 2.0 if k[1] == 1 else 0.5 for k in uniform(*a)}))))


def times():
    row = fixture()[0]
    cut = b._utc("2024-01-01T10:05Z")
    for name, value in [("null", None), ("empty", ""), ("false", False), ("zero", 0),
                        ("naive", "2024-01-01T10:01"), ("before_post", "2024-01-01T09:59Z"),
                        ("exact_cutoff", "2024-01-01T10:05Z"), ("after_cutoff", "2024-01-01T10:06Z")]:
        r = dict(row, result_time=value)
        outcome(name, lambda: len(b.train_known_before([r], cut)))
        outcome(name + "_entry", lambda: b._race_cutoffs(r))
    summer = dict(row, post_time="2024-11-03T01:30:00-04:00",
                  result_time="2024-11-03T01:15:00-05:00")
    outcome("dst_repeat_offsets", lambda: len(b.train_known_before([summer], b._utc("2024-11-03T06:30Z"))))
    # In-window first test decision falls one minute after the prior day's post.
    rows = fixture()
    prior = rows[29]
    prior["post_time"] = prior["race_date"] + "T14:59Z"
    current = rows[30]
    current["decision_time"] = current["race_date"] + "T00:00+09:00"
    def early(view):
        return [(h, {**f, "fetched_at": "2024-01-30T14:58Z"}) for h, f in feature(view)] if view["race_id"] == current["race_id"] else feature(view)
    for result in (None, "2024-01-31T00:03+09:00"):
        if result:
            prior["result_time"] = result
        seen = []
        def pred(train, test, cache):
            if test[0]["race_id"] == current["race_id"]:
                seen.append(any(r["race_id"] == prior["race_id"] for r in train))
            return uniform(train, test, cache)
        run(rows, pred, cache=b.build_feature_cache(rows, early))
        print(f"near_post_result={result} train_visible={seen}")


def sources():
    rows = fixture()
    by_id = {r["race_id"]: r for r in rows}
    for name in (" snapshot", "snapshot ", "Snapshot", "arena_feed"):
        cache = b.build_feature_cache(rows, lambda v: [(h, {**f, "source": name}) for h, f in feature(v)])
        outcome(repr(name), lambda: run(rows, cache=cache) and None)
    for label, value in (("string", "snapshot"), ("list", ["snapshot"]),
                         ("reserved_source", {"snapshot": ["source"]}),
                         ("reserved_fetched_at", {"snapshot": ["fetched_at"]})):
        outcome(label + "_allowlist", lambda: b.frozen_split_spec(rows, allowed_features=value))
    def mixed(view):
        winner = next(h["umaban"] for h in by_id[view["race_id"]]["horses"] if h["finish_position"] == 1)
        return [(h, {**f, "nested": {"source": "final_result", "signal": h["umaban"] == winner}})
                for h, f in feature(view)]
    def score(train, test, cache):
        return {k: 0.95 if cache[k]["nested"]["signal"] else 0.05 for k in uniform(train, test, cache)}
    outcome("allowed_root_nested_result", lambda: delta(run(rows, score, cache=b.build_feature_cache(rows, mixed))))


def fingerprint():
    rows = fixture()
    reverse = rows[::-1]
    spec = freeze(rows)
    print(f"same_spec_reordered={spec['sha256'] == freeze(reverse)['sha256']}")
    def order_predict(train, test, cache):
        favored = 1 if train[0]["race_date"] == "2024-01-01" else 2
        return {k: 0.9 if k[1] == favored else 0.1 for k in uniform(train, test, cache)}
    print(f"order_delta_first={delta(run(rows, order_predict, spec=spec))} "
          f"order_delta_reverse={delta(run(reverse, order_predict, spec=spec))}")
    duplicate = rows + [copy.deepcopy(rows[31])]
    print(f"dup_fingerprint_changed={b.data_fingerprint(rows) != b.data_fingerprint(duplicate)}")
    outcome("duplicate_eval", lambda: run(duplicate) and None)
    print(f"baseline_eval_count={run(rows)['results']['probe'][0]['n_races']}")


def ledger():
    rows = fixture()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for exc in (SystemExit, GeneratorExit):
            path = root / exc.__name__
            def fail(*_):
                raise exc("fixture")
            outcome(exc.__name__, lambda: run(rows, fail, ledger=path))
            print(f"{exc.__name__}_events={[json.loads(x)['status'] for x in path.read_text().splitlines()]}")
        path = root / "invalid-hypotheses"
        outcome("invalid_hypotheses", lambda: run(rows, ledger=path, hypotheses=None))
        print(f"invalid_hypotheses_events={[json.loads(x)['status'] for x in path.read_text().splitlines()]}")
        outcome("start_write_directory", lambda: run(rows, ledger=root))
        orig = b._ledger_append
        path = root / "end-failure"
        def end_write_fails(p, row):
            if row["event"] == "end":
                raise OSError("simulated end write failure")
            orig(p, row)
        def fail(*_):
            raise ValueError("original failure")
        with patch.object(b, "_ledger_append", end_write_fails):
            outcome("end_write_failure", lambda: run(rows, fail, ledger=path))
        print(f"end_failure_events={[json.loads(x)['status'] for x in path.read_text().splitlines()]}")


def mutant():
    path = Path(b.__file__)
    text = path.read_text()
    # Deliberately truncate terminal logging for GeneratorExit only.
    needle = 'except BaseException as exc:'
    if text.count(needle) != 1:
        raise RuntimeError("unexpected mutant anchor")
    with TemporaryDirectory() as directory:
        copy_path = Path(directory) / "mutant.py"
        copy_path.write_text(text.replace(needle, needle + '\n        if isinstance(exc, GeneratorExit):\n            raise'))
        proc = subprocess.run([sys.executable, str(copy_path), "--selftest"], capture_output=True, text=True)
        print(f"generator_exit_mutant_selftest_exit={proc.returncode} pass_banner={'自己テストOK' in proc.stdout}")
        replay = subprocess.run([sys.executable, "-c",
            "import runpy,sys; from importlib.util import spec_from_file_location,module_from_spec;"
            "s=spec_from_file_location('backtest_batch',sys.argv[1]); m=module_from_spec(s);"
            "s.loader.exec_module(m); sys.modules['backtest_batch']=m;"
            "sys.argv=[sys.argv[2],'ledger']; runpy.run_path(sys.argv[0],run_name='__main__')",
            str(copy_path), str(Path(__file__).resolve())], check=True, capture_output=True, text=True)
        for line in replay.stdout.splitlines():
            if line.startswith("GeneratorExit_events"):
                print("mutant_" + line)


if __name__ == "__main__":
    cases = {fn.__name__: fn for fn in (output, times, sources, fingerprint, ledger, mutant)}
    ap = argparse.ArgumentParser()
    ap.add_argument("case", choices=cases)
    cases[ap.parse_args().case]()
