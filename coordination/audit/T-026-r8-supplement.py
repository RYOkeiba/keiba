"""Synthetic T-026 review fixtures. Set PYTHONPATH to the audited ml_pipeline."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from unittest.mock import patch

import backtest_batch as batch
import isolated_predictor as isolated

legacy_spec = importlib.util.spec_from_file_location(
    "legacy", Path(__file__).with_name("T-026-r7-probe-v8.py"))
legacy = importlib.util.module_from_spec(legacy_spec)
legacy_spec.loader.exec_module(legacy)


def features():
    rows = legacy.fixture()
    spec = batch.frozen_split_spec(rows, 1, 1, 1, allowed_features={"snapshot": ["q"]})
    base_cache = batch.build_feature_cache(rows, legacy.feature)
    winners = {r["race_id"]: next(h["umaban"] for h in r["horses"]
                                 if h["finish_position"] == 1) for r in rows}

    def with_value(key, value):
        return {k: {**v, key: value(k)} for k, v in base_cache.items()}

    for label, key, value in (
        ("undeclared", "unexpected", 1),
        ("nested", "q", {"sample": 1}),
        ("nonfinite", "q", float("inf")),
    ):
        cache = with_value(key, lambda _: value)
        legacy.outcome(label, lambda: legacy.run(rows, spec=spec, cache=cache) and None)

    def predict(train, test, cache):
        return {k: cache[k]["q"] for k in legacy.uniform(train, test, cache)}

    for name, winner_share in (("neutral", 0.5), ("score_derived", 0.9)):
        cache = with_value("q", lambda k: winner_share if k[1] == winners[k[0]] else 1 - winner_share)
        result = legacy.run(rows, predict, spec=spec, cache=cache)
        print(f"{name}.spec={result['spec_sha256']} {name}.delta_LL={legacy.delta(result)}")

    cache = with_value("q", lambda _: 0.5)

    def recalibrate(train, test, per_call_cache):
        for key in legacy.uniform(train, test, per_call_cache):
            per_call_cache[key]["q"] = 0.75 if key[1] == 1 else 0.25
        return legacy.uniform(train, test, per_call_cache)

    result = legacy.run(rows, spec=spec, cache=cache,
                        hypotheses={"recalibrate": recalibrate, "probe": predict})
    print(f"cache_mutation_following_hypothesis.delta_LL={legacy.delta(result)}")
    print(f"cache_mutation_caller_value={cache[(rows[31]['race_id'], 1)]['q']}")


def ordering():
    rows = legacy.fixture()
    day = rows[31]["race_date"]
    rows[31]["race_id"] = "tie-z"
    rows.append(dict(rows[31], race_id="tie-a", decision_time=day + "T18:00+09:00"))
    rows.append(dict(rows[31], race_id="tie-0-later", decision_time=day + "T09:30Z"))
    spec = legacy.freeze(rows)
    cache = batch.build_feature_cache(rows, legacy.feature)

    def replay(records, supplied_cache):
        seen = []

        def ordered(train, test, received_cache):
            seen.append((test[0]["race_id"], tuple(received_cache)))
            return legacy.uniform(train, test, received_cache)

        result = legacy.run(records, ordered, spec=spec, cache=supplied_cache)
        return seen, result["results"]

    one = replay(rows, cache)
    two = replay(list(reversed(rows)), dict(reversed(list(cache.items()))))
    print(f"equivalent_cutoffs_order={[k for k, _ in one[0] if k.startswith('tie-')]}")
    order = [k for k, _ in one[0] if k.startswith("tie-")]
    print(f"reversed_trace_and_results_equal={one == two}")
    assert order == ["tie-a", "tie-z", "tie-0-later"], order
    legacy.outcome("mixed_id", lambda: legacy.run(rows + [dict(rows[31], race_id=42)]) and None)
    legacy.outcome("integer_ids", lambda: legacy.run(
        [dict(row, race_id=i) for i, row in enumerate(rows)]) and None)

    for reverse in (False, True):
        controls = legacy.fixture()
        cache = batch.build_feature_cache(controls, legacy.feature)
        key = (controls[31]["race_id"], 1)
        cache[key] = {"source": "snapshot", "fetched_at": controls[31]["decision_time"]}
        supplied = dict(reversed(list(cache.items()))) if reverse else cache
        legacy.outcome(f"feature_at_cutoff.reverse={reverse}",
                       lambda: legacy.run(controls, cache=supplied) and None)


def worker():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "marker").write_text("0.5")
        (root / "r8_fixture.py").write_text(
            "from pathlib import Path\n"
            "import os\n"
            "import sys\n"
            "calls = 0\n"
            "class Prob(float):\n    pass\n"
            "class Scores(dict):\n    pass\n"
            "def state(train, test, cache):\n"
            "    global calls\n    calls += 1\n    return {('state', 1): calls}\n"
            "def inputs(train, test, cache):\n"
            "    marker = Path(__file__).with_name('marker').read_text()\n"
            "    return {('fixture_file', 1): float(marker),\n"
            "            ('fixture_env', 1): int('R8_TEST_MARKER' in os.environ)}\n"
            "def output(train, test, cache):\n"
            "    return {(r['race_id'], h['umaban']): Prob(0.5)\n"
            "            for r in test for h in r['horses']}\n"
            "def derived_dict(train, test, cache):\n"
            "    return Scores(output(train, test, cache))\n"
            "def hash_sample(train, test, cache):\n"
            "    return {('hash_sample', 1): hash('r8-fixture')}\n"
            "def failed(train, test, cache):\n"
            "    raise ValueError('fixture worker failure')\n"
            "def diagnostic(train, test, cache):\n"
            "    print('ordinary diagnostic')\n    return {}\n"
            "def bounded_output(train, test, cache):\n"
            "    sys.stderr.write('d' * 131072)\n"
            "    return {('fixture', i): 0.5 for i in range(4096)}\n"
        )

        def use(name, check):
            client = isolated.make_isolated_predictor("r8_fixture:" + name, str(root), timeout=5)
            try:
                check(client)
            finally:
                client.close()
            return client._proc.returncode

        with patch.dict(os.environ, {"R8_TEST_MARKER": "fixture"}):
            use("inputs", lambda client: print(f"fixture_file_env={client([], [], {})}"))
        code = use("state", lambda client: print(f"reused_calls={[client([], [], {})[('state', 1)] for _ in range(2)]}"))
        print(f"closed_child_returncode={code}")
        use("state", lambda client: print(f"fresh_worker_calls={client([], [], {})[('state', 1)]}"))
        for name in ("output", "derived_dict"):
            use(name, lambda client: legacy.outcome(
                f"isolated_{name}", lambda: legacy.delta(legacy.run(legacy.fixture(), client))))
        hashes = []
        for _ in range(4):
            use("hash_sample", lambda client: hashes.append(client([], [], {})[("hash_sample", 1)]))
        print(f"distinct_fresh_hashes={len(set(hashes))}/{len(hashes)}")

        failed = isolated.make_isolated_predictor("r8_fixture:failed", str(root), timeout=5)
        pid = failed._proc.pid
        try:
            legacy.outcome("failed_worker", lambda: failed([], [], {}))
            deadline = time.monotonic() + 1
            exit_status = None
            while exit_status is None and time.monotonic() < deadline:
                exit_status = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT | os.WNOHANG)
                if exit_status is None:
                    time.sleep(0.01)
            print(f"failed_worker_waitable_before_close={exit_status is not None}")
        finally:
            failed.close()
        legacy.outcome("failed_worker_wait_after_close", lambda: os.waitpid(pid, os.WNOHANG))

        use("diagnostic", lambda client: legacy.outcome(
            "ordinary_stdout_diagnostic", lambda: client([], [], {})))
        use("bounded_output", lambda client: print(
            f"bounded_stdout_entries={len(client([], [], {}))} "
            f"bounded_stderr_bytes={os.fstat(client._stderr.fileno()).st_size}"))


def ledger():
    rows = legacy.fixture()
    cache = batch.build_feature_cache(rows, legacy.feature)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = root / "invalid-spec"
        legacy.outcome("invalid_spec", lambda: batch.evaluate_batch(
            None, rows, {"probe": legacy.uniform}, cache, expected_sha256="fixture",
            correction_method="none", lockbox_start="2025-01-01", ledger_path=path))
        print(f"invalid_spec_ledger_exists={path.exists()}")
        original = batch._ledger_append
        path = root / "partial-end"

        def interrupted(destination, row):
            if row["event"] == "start":
                original(destination, row)
                return
            with destination.open("a") as stream:
                stream.write('{"event":"end"')
            raise OSError("fixture: interrupted terminal append")

        def fail(*_):
            raise ValueError("fixture: original prediction failure")

        with patch.object(batch, "_ledger_append", interrupted):
            legacy.outcome("partial_end", lambda: legacy.run(rows, fail, ledger=path))
        first, last = path.read_text().splitlines()
        print(f"partial_end_first_status={json.loads(first)['status']}")
        legacy.outcome("partial_end_last_json", lambda: json.loads(last))


def mutants():
    cases = (
        (Path(batch.__file__), "or not allowed_features", "", (), "allow_empty_allowlist"),
        (Path(batch.__file__), 'key=lambda x: (_utc(x["decision_time"]), x["race_id"])',
         'key=lambda x: x["race_id"]', (), "sort_by_race_id_only"),
        (Path(isolated.__file__), "if not ready:", "if True:", (Path(isolated.WORKER),),
         "always_timeout"),
    )
    for source, anchor, replacement, companions, label in cases:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for companion in companions:
                (root / companion.name).write_bytes(companion.read_bytes())
            target = root / source.name
            original = source.read_text()
            if original.count(anchor) != 1:
                raise RuntimeError(f"unexpected mutation anchor: {label}")
            target.write_text(original.replace(anchor, replacement))
            env = dict(os.environ, PYTHONPATH=str(Path(batch.__file__).resolve().parent))
            run = subprocess.run([sys.executable, str(target), "--selftest"], env=env,
                                 capture_output=True, text=True, timeout=30)
            print(f"{label}.exit={run.returncode} {label}.pass_banner={'自己テストOK' in run.stdout}")
            if run.returncode:
                print(f"{label}.last_error={run.stderr.splitlines()[-1]}")
            if label == "sort_by_race_id_only":
                env["PYTHONPATH"] = str(root) + os.pathsep + env["PYTHONPATH"]
                probe = subprocess.run([sys.executable, __file__, "ordering"], env=env,
                                       capture_output=True, text=True, timeout=30)
                print(f"{label}.independent_exit={probe.returncode}")
                print(f"{label}.independent_error={probe.stderr.splitlines()[-1]}")


if __name__ == "__main__":
    cases = {func.__name__: func for func in (features, ordering, worker, ledger, mutants)}
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=cases)
    cases[parser.parse_args().case]()
