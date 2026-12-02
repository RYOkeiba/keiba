"""T-026 R9 synthetic checks. Point PYTHONPATH at the audited ml_pipeline."""
import argparse
import copy
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unicodedata

import backtest_batch as batch
import isolated_predictor as iso


def observed(label, call):
    try:
        value = call()
    except Exception as exc:
        value = type(exc).__name__
    print(f"{label}={value}")
    return value


def records():
    from datetime import date, timedelta
    return [
        dict(race_id=day, race_date=day, decision_time=day + "T09:00Z",
             post_time=day + "T10:00Z",
             horses=[dict(umaban=i, finish_position=i, market_prob=.5) for i in (1, 2)])
        for day in [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(65)]
    ]


def freeze(data):
    return batch.frozen_split_spec(data, 1, 1, 1, allowed_features={"snapshot": ["q"]})


def evaluate(data, spec, hypotheses, cache=None, ledger=None):
    return batch.evaluate_batch(spec, data, hypotheses, cache or {},
                                expected_sha256=spec["sha256"], correction_method="none",
                                lockbox_start="2025-01-01", ledger_path=ledger)


def uniform(train, test, cache):
    return scores(test, .5)


def scores(test, p):
    return {(r["race_id"], h["umaban"]): p if h["umaban"] == 1 else 1 - p
            for r in test for h in r["horses"]}


def metric(result):
    return result["results"]["probe"][0]["stats"]["mean_diff_model_minus_market"]


def normalization():
    data = records()
    for row in data:
        row["aux"] = {"a": 1, "b": 2}
    reordered = copy.deepcopy(data)
    for row in reordered:
        row["aux"] = {"b": 2, "a": 1}
    spec = freeze(data)

    def by_train_metadata(train, test, cache):
        return scores(test, .9 if next(iter(train[0]["aux"])) == "a" else .1)

    print(f"train_mapping_hash_equal={spec['sha256'] == freeze(reordered)['sha256']}")
    for label, rows in (("a_then_b", data), ("b_then_a", reordered)):
        observed(label, lambda: metric(evaluate(rows, spec, {"probe": by_train_metadata})))

    data = records()
    first = data[31]
    first["race_id"] = "café"
    second = dict(first, race_id=unicodedata.normalize("NFD", first["race_id"]),
                  decision_time=first["race_date"] + "T18:00+09:00")
    data.append(second)
    spec = freeze(data)
    seen = []

    def trace(train, test, cache):
        seen.append(test[0]["race_id"])
        return uniform(train, test, cache)

    a = evaluate(data, spec, {"probe": trace})
    order = list(seen)
    seen.clear()
    b = evaluate(data[::-1], spec, {"probe": trace})
    print(f"equal_utc_tie_order_equal={order == seen} results_equal={a['results'] == b['results']}")
    aliases = [key for key in order if unicodedata.normalize("NFC", key) == "café"]
    print(f"unicode_nfc_equivalent_ids_scored={len(aliases)} ids={ascii(aliases)}")


def ordering_control():
    data = records()
    first = data[31]
    first["race_id"] = "tie-z"
    day = first["race_date"]
    data.extend((dict(first, race_id="tie-a", decision_time=day + "T18:00+09:00"),
                 dict(first, race_id="tie-0-later", decision_time=day + "T09:30Z")))
    seen = []

    def trace(train, test, cache):
        race_id = test[0]["race_id"]
        if race_id.startswith("tie-"):
            seen.append(race_id)
        return uniform(train, test, cache)

    evaluate(data, freeze(data), {"probe": trace})
    print(f"clock_order={seen}")
    if seen != ["tie-a", "tie-z", "tie-0-later"]:
        raise AssertionError(seen)


def cache_mutation():
    data = records()
    spec = freeze(data)
    cache = {(r["race_id"], h["umaban"]): {"q": .5, "source": "snapshot",
              "fetched_at": r["race_date"] + "T08:00Z"} for r in data for h in r["horses"]}

    def probe(train, test, features):
        return {k: features[k]["q"] for k in uniform(train, test, features)}

    def calibrate_local(train, test, features):
        for k in uniform(train, test, features):
            features[k]["q"] = .75 if k[1] == 1 else .25
        return uniform(train, test, features)

    with TemporaryDirectory() as tmp:
        hashes = []
        for label, hypotheses in (
            ("calibrate_first", {"calibrate": calibrate_local, "probe": probe}),
            ("probe_first", {"probe": probe, "calibrate": calibrate_local}),
        ):
            ledger = Path(tmp) / label
            print(f"{label}.delta_ll={metric(evaluate(data, spec, hypotheses, cache, ledger))}")
            row = batch.load_runs(ledger)[-1]
            hashes.append((row["spec_sha256"], row["data_fingerprint"], row["feature_cache_sha256"],
                           row["hypotheses"]))
        print(f"recorded_inputs_and_hypothesis_ids_equal={hashes[0] == hashes[1]}")


def clock():
    data = records()
    training = data[29]
    training.update(post_time="2024-01-30T23:59:00+09:00",
                    decision_time="2024-01-30T23:58:00+09:00")
    data[30]["decision_time"] = "2024-01-31T00:01:00+09:00"
    for label, result_time in (("missing", None), ("after_cutoff", "2024-01-31T00:03:00+09:00")):
        training["result_time"] = result_time
        seen = []

        def trace(train, test, cache):
            if test[0]["race_id"] == data[30]["race_id"]:
                seen.append(training["race_id"] in {r["race_id"] for r in train})
            return uniform(train, test, cache)

        evaluate(data, freeze(data), {"probe": trace})
        print(f"{label}.train_includes_last_race={seen}")


def ledger():
    cases = {
        "empty": b"",
        "crlf": b'{"event":"start"}\r\n{"event":"end"}\r\n',
        "bom_single": b'\xef\xbb\xbf{"event":"start"}\n',
        "bom_multiple": b'\xef\xbb\xbf{"event":"start"}\n{"event":"end"}\n',
        "partial_tail": b'{"event":"start"}\n{"event":',
        "invalid_terminated_tail": b'{"event":"start"}\ninvalid\n',
        "multiple_invalid": b'{"event":"start"}\nbad\nbadder\n',
        "valid_nonobject": b'{"event":"start"}\nnull\n',
    }
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "ledger.jsonl"
        for name, contents in cases.items():
            path.write_bytes(contents)
            observed(name, lambda: batch.load_runs(path))

        data = records()
        path.unlink()
        original = os.write

        def short_write(fd, line):
            if json.loads(line)["event"] == "end":
                return original(fd, line[:17])
            return original(fd, line)

        with patch.object(batch.os, "write", short_write):
            observed("short_end_evaluate", lambda: bool(evaluate(data, freeze(data), {"probe": uniform}, ledger=path)))
        print(f"short_end_valid_statuses={[r['status'] for r in batch.load_runs(path)]}")
        evaluate(data, freeze(data), {"probe": uniform}, ledger=path)
        observed("append_after_short_end", lambda: batch.load_runs(path))

        path.unlink()
        invalid = dict(freeze(data), sha256=object())
        observed("invalid_spec_member", lambda: evaluate(data, invalid, {"probe": uniform}, ledger=path))
        print(f"invalid_spec_member_ledger_exists={path.exists()}")


WORKER_MODULE = r"""
from pathlib import Path
import subprocess
import sys
import time

def number(train, test, cache):
    return {("probe", 1): {"negative_zero": -0.0, "big_int": 10**1000,
                           "conversion_limit": 10**5000, "nan": float("nan")}[train[0]]}

def echo_size(train, test, cache):
    return {(test[0], 1): len(train[0])}

def large(train, test, cache):
    return {("x" * train[0], 1): .5}

def hash_probe(train, test, cache):
    return {("probe", 1): hash("r9-synthetic")}

def descendants(train, test, cache):
    grandchild = "import os, sys, time; from pathlib import Path; Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(8)"
    child = "import os, sys, signal, subprocess, time; from pathlib import Path; signal.signal(signal.SIGTERM, signal.SIG_IGN); subprocess.Popen([sys.executable, '-c', sys.argv[3], sys.argv[2]]); Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(8)"
    subprocess.Popen([sys.executable, "-c", child, train[0], train[1], grandchild])
    deadline = time.monotonic() + 4
    while not all(Path(p).exists() for p in train) and time.monotonic() < deadline:
        time.sleep(.01)
    time.sleep(8)
"""


def process_state(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return "absent"


def worker():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "probe_worker.py").write_text(WORKER_MODULE)

        def make(name, **kwargs):
            return iso.make_isolated_predictor(f"probe_worker:{name}", tmp, **kwargs)

        for name in ("negative_zero", "big_int", "conversion_limit", "nan"):
            def call():
                value = make("number")([name], [], {})[("probe", 1)]
                if type(value) is int:
                    return f"{type(value).__name__} digits={len(str(value))}"
                return f"{value!r} sign={math.copysign(1, value)}"
            observed(name, call)

        ctl = "a\n\r\t\0"
        observed("control_and_large_input", lambda: make("echo_size")(["x" * (2**20)], [ctl], {})[(ctl, 1)])
        invalid = make("echo_size")
        observed("nan_input", lambda: invalid([float("nan")], [ctl], {}))
        print(f"nan_input_worker_started={invalid.last_pid is not None}")
        observed("default_reply_cap", lambda: len(make("large", timeout=10)([iso.MAX_REPLY_BYTES], [], {})))
        hash_probe = make("hash_probe")
        print(f"distinct_hashes={len({hash_probe([], [], {})[('probe', 1)] for _ in range(4)})}/4")
        observed("evaluator_negative_zero", lambda: evaluate(
            records(), freeze(records()), {"probe": lambda t, s, c: scores(s, -0.0)}))

        child_files = [root / name for name in ("child", "grandchild")]
        pred = make("descendants", timeout=1.5)
        start = time.monotonic()
        observed("descendant_timeout", lambda: pred([str(p) for p in child_files], [], {}))
        print(f"timeout_seconds={time.monotonic() - start:.3f} deadline={pred.timeout}")
        for role, pid in [("worker", pred.last_pid), *[(p.name, int(p.read_text())) for p in child_files]]:
            print(f"{role}.state={process_state(pid)}")
        print(f"worker.cwd_removed={not Path(pred.last_cwd).exists()}")


def protocol():
    # Substitute a test transport at the process boundary. No predictor module is loaded.
    with TemporaryDirectory() as tmp:
        fixture = Path(tmp) / "transport.py"
        fixture.write_text(
            "import sys\n"
            "from pathlib import Path\n"
            "sys.stdin.readline()\n"
            "sys.stdout.buffer.write(Path(sys.argv[1]).read_bytes())\n"
            "sys.stdout.flush()\n"
            "sys.exit(int(sys.argv[2]))\n"
        )
        cases = (
            ("valid", b'{"out":[]}\n', 0),
            ("nonzero_exit", b'{"out":[]}\n', 7),
            ("wrong_shape", b'{"other":[]}\n', 0),
            ("duplicate_field", b'{"out":[],"out":[]}\n', 0),
            ("nested", b'[' * 10000 + b']' * 10000 + b'\n', 0),
            ("integer_digits", b'{"out":[[["p",1],' + b'1' * 5001 + b']]}\n', 0),
            ("invalid_utf8", b'{"out":[[["\xff",1],0.5]]}\n', 0),
        )
        payload = Path(tmp) / "reply.json"
        with patch.object(iso, "WORKER", fixture):
            for name, reply, code in cases:
                payload.write_bytes(reply)
                client = iso.make_isolated_predictor(str(payload), str(code), timeout=2)
                observed(name, lambda: client([], [], {}))
                print(f"{name}.reaped={process_state(client.last_pid) == 'absent'} cwd_removed={not Path(client.last_cwd).exists()}")


def mutations():
    cases = (
        (batch, "if i == len(lines) - 1:", "if False:", "reject_partial_final_line"),
        (batch, 'key=lambda x: (_utc(x["decision_time"]), x["race_id"])',
         'key=lambda x: x["race_id"]', "sort_only_by_race_id"),
        (batch, "dict(sorted(v.items()))", "dict(v.items())", "keep_feature_insertion_order"),
    )
    env = dict(os.environ, PYTHONPATH=str(Path(batch.__file__).parent))
    for module, anchor, replacement, label in cases:
        with TemporaryDirectory() as tmp:
            src = Path(module.__file__)
            mutant = Path(tmp) / src.name
            original = src.read_text()
            if original.count(anchor) != 1:
                raise ValueError(f"{label}: mutation anchor count != 1")
            mutant.write_text(original.replace(anchor, replacement))
            result = subprocess.run([sys.executable, str(mutant), "--selftest"], env=env,
                                    capture_output=True, text=True, timeout=45)
            print(f"{label}.exit={result.returncode} pass={'自己テストOK' in result.stdout}")
            if result.returncode:
                print(f"{label}.last_error={result.stderr.splitlines()[-1]}")
            if label == "sort_only_by_race_id":
                mutant_env = dict(env, PYTHONPATH=tmp + os.pathsep + env["PYTHONPATH"])
                replay = subprocess.run([sys.executable, __file__, "ordering_control"], env=mutant_env,
                                        capture_output=True, text=True, timeout=15)
                print(f"{label}.independent_exit={replay.returncode} {replay.stdout.strip()}")


if __name__ == "__main__":
    cases = {fn.__name__: fn for fn in (normalization, ordering_control, cache_mutation, clock, ledger, worker, protocol, mutations)}
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=cases)
    cases[parser.parse_args().case]()
