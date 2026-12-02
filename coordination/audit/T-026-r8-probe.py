"""Synthetic-only checks. Run with target ml_pipeline on PYTHONPATH."""
import argparse
import copy
import json
import os
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import backtest_batch as batch
import isolated_predictor as iso


def rows():
    result = []
    for i in range(65):
        day = (date(2024, 1, 1) + timedelta(days=i)).isoformat()
        result.append(dict(race_id=day, race_date=day, decision_time=day + "T09:00Z",
                           post_time=day + "T10:00Z", horses=[
                               dict(umaban=1, finish_position=1, market_prob=.5),
                               dict(umaban=2, finish_position=2, market_prob=.5)]))
    return result


def uniform(train, test, cache):
    return {(r["race_id"], h["umaban"]): .5 for r in test for h in r["horses"]}


def freeze(data, keys=()):
    return batch.frozen_split_spec(data, 1, 1, 1, allowed_features={"snapshot": list(keys)})


def evaluate(data, predictor=uniform, *, cache=None, spec=None, ledger=None):
    if spec is None:
        spec = freeze(data)
    if cache is None:
        cache = {}
    return batch.evaluate_batch(spec, data, {"probe": predictor}, cache,
                                expected_sha256=spec["sha256"], correction_method="none",
                                lockbox_start="2025-01-01", ledger_path=ledger)


def features(view, **extra):
    return [(h, {"source": "snapshot", "fetched_at": view["race_date"] + "T08:00Z", **extra})
            for h in view["horses"]]


def delta(result):
    return result["results"]["probe"][0]["stats"]["mean_diff_model_minus_market"]


def capture(label, fn):
    try:
        value = fn()
    except (Exception, KeyboardInterrupt) as exc:
        print(f"{label}={type(exc).__name__}")
    else:
        print(f"{label}={value if value is not None else 'accepted'}")


def provenance():
    data = rows()
    winners = {r["race_id"]: next(h["umaban"] for h in r["horses"] if h["finish_position"] == 1) for r in data}
    spec = freeze(data, ["q"])

    def cb(view):
        return [(h, {**f, "q": .95 if h["umaban"] == winners[view["race_id"]] else .05})
                for h, f in features(view)]

    def pred(train, test, cache):
        return {k: cache[k]["q"] for k in uniform(train, test, cache)}

    for label, declaration in (("list_allowlist", ["snapshot"]), ("reserved_key", {"snapshot": ["source"]})):
        capture(label, lambda: batch.frozen_split_spec(data, 1, 1, 1, allowed_features=declaration))
    cache = batch.build_feature_cache(data, cb)
    print(f"declared_value_delta={delta(evaluate(data, pred, cache=cache, spec=spec))}")
    for label, extra in (("undeclared", {"z": 1}), ("nested", {"q": {"n": 1}}),
                         ("nonfinite", {"q": float("inf")})):
        capture(label, lambda: evaluate(data, pred, spec=spec,
            cache=batch.build_feature_cache(data, lambda v: features(v, **extra))))


def order():
    data = rows()
    twin = copy.deepcopy(data[31])
    twin.update(race_id="zz", decision_time=twin["race_date"] + "T18:00+09:00")
    data.append(twin)
    spec = freeze(data)
    seen = []
    def pred(train, test, cache):
        seen.append(test[0]["race_id"])
        return uniform(train, test, cache)
    a = evaluate(data, pred, spec=spec)
    first = list(seen)
    seen.clear()
    b = evaluate(data[::-1], pred, spec=spec)
    print(f"equal_instant_sequence_equal={first == seen} results_equal={a['results'] == b['results']} "
          f"tie_ids={[x for x in seen if x in (twin['race_date'], 'zz')]}")
    for bad in (123, True, ["x"]):
        edited = copy.deepcopy(data)
        edited[-1]["race_id"] = bad
        capture("race_id_" + type(bad).__name__, lambda: evaluate(edited) and None)

    spec = freeze(data, ["a", "b"])
    a_cache = batch.build_feature_cache(data, lambda v: features(v, a=1, b=2))
    b_cache = {k: dict(reversed(list(v.items()))) for k, v in reversed(list(a_cache.items()))}
    def order_pred(train, test, cache):
        out = {}
        for k in uniform(train, test, cache):
            keys = list(cache[k])
            favored = 1 if keys.index("a") < keys.index("b") else 2
            out[k] = .9 if k[1] == favored else .1
        return out
    print(f"cache_hash_equal={batch.cache_fingerprint(a_cache) == batch.cache_fingerprint(b_cache)} "
          f"cache_delta_original={delta(evaluate(data, order_pred, cache=a_cache, spec=spec))} "
          f"cache_delta_reversed={delta(evaluate(data, order_pred, cache=b_cache, spec=spec))}")


def ledger():
    data = rows()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        invalid = root / "invalid"
        capture("invalid_spec", lambda: batch.evaluate_batch(None, data, {"probe": uniform}, {},
                expected_sha256="x", correction_method="none", lockbox_start="2025-01-01", ledger_path=invalid))
        print(f"invalid_spec_ledger_exists={invalid.exists()}")
        no_hyp = root / "no_hyp"
        spec = freeze(data)
        capture("no_hyp", lambda: batch.evaluate_batch(
            spec, data, None, {}, expected_sha256=spec["sha256"], correction_method="none",
            lockbox_start="2025-01-01", ledger_path=no_hyp))
        print(f"no_hyp_events={[json.loads(l)['status'] for l in no_hyp.read_text().splitlines()]}")
        original = batch._ledger_append
        partial = root / "partial"
        def partial_write(path, row):
            if row["event"] == "end":
                with path.open("a") as f:
                    f.write('{"event":')
                raise OSError("synthetic partial write")
            original(path, row)
        def failure(*_):
            raise ValueError("synthetic callback error")
        with patch.object(batch, "_ledger_append", partial_write):
            capture("partial_write_original_error", lambda: evaluate(data, failure, ledger=partial))
        capture("partial_ledger_parse", lambda: [json.loads(l) for l in partial.read_text().splitlines()])


MODULE = """
import os
import sys
import time
from pathlib import Path

calls = 0
def flags(train, test, cache):
    import __main__
    base = Path(__file__).parent
    return {("file", 1): float((base / "synthetic.txt").read_text() == "fixture"),
            ("env", 1): float("AUDIT_R8_SENTINEL" in os.environ),
            ("memory", 1): float(hasattr(__main__, "AUDIT_R8_SENTINEL"))}

def state(train, test, cache):
    global calls
    calls += 1
    return {("probe", 1): calls}

def stderr(train, test, cache):
    sys.stderr.write("e" * 1048576)
    sys.stderr.flush()
    return {("probe", 1): 1}

def large(train, test, cache):
    return {("fixture", i): .5 for i in range(16000)}

def partial(train, test, cache):
    print("{", end="", flush=True)
    time.sleep(.6)
    return {}

def slow(train, test, cache):
    time.sleep(2)
    return {}

class Derived(dict):
    pass

def subtype(train, test, cache):
    return Derived({(r["race_id"], h["umaban"]): .5 for r in test for h in r["horses"]})
"""


def worker():
    import __main__
    __main__.AUDIT_R8_SENTINEL = True
    makers = []
    with TemporaryDirectory() as tmp:
        (Path(tmp) / "fixture_worker.py").write_text(MODULE)
        (Path(tmp) / "synthetic.txt").write_text("fixture")

        def make(name, timeout=2):
            worker = iso.make_isolated_predictor("fixture_worker:" + name, tmp, timeout)
            makers.append(worker)
            return worker
        try:
            with patch.dict(os.environ, {"AUDIT_R8_SENTINEL": "fixture"}):
                print(f"file_env_memory={make('flags')([], [], {})}")
            p = make("state")
            print(f"reuse={p([], [], {})[('probe', 1)]},{p([], [], {})[('probe', 1)]} "
                  f"fresh={make('state')([], [], {})[('probe', 1)]}")
            p = make("stderr")
            print(f"stderr_reply={p([], [], {})[('probe', 1)]} stderr_bytes={os.fstat(p._stderr.fileno()).st_size}")
            print(f"large_protocol_reply_items={len(make('large')([], [], {}))}")
            p = make("partial", 0.25)
            start = time.monotonic()
            capture("partial_stdout", lambda: p([], [], {}))
            elapsed = time.monotonic() - start
            print(f"partial_elapsed_gt_timeout={elapsed > p.timeout} timed_out={p._proc.poll() is not None}")
            p = make("slow", 0.25)
            capture("normal_timeout", lambda: p([], [], {}))
            print(f"direct_child_reaped={p._proc.returncode is not None} temp_dir_retained={Path(p._cwd).exists()}")
            p = make("subtype")
            target = [{"race_id": "probe", "horses": [{"umaban": 1}]}]
            capture("worker_dict_subclass_parent_type", lambda: type(p([], target, {})).__name__)
            capture("worker_dict_subclass_batch", lambda: delta(evaluate(rows(), p)))
        finally:
            for p in makers:
                p.close()
                for stream in (p._proc.stdin, p._proc.stdout):
                    stream.close()
                Path(p._cwd).rmdir()
    del __main__.AUDIT_R8_SENTINEL


def mutant():
    source = Path(iso.__file__)
    original = source.read_text()
    needle = "            self.close()\n            raise TimeoutError"
    if original.count(needle) != 1:
        raise ValueError("unexpected timeout anchor")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in ("isolated_worker.py", "backtest_batch.py", "time_series_split.py", "t001_contract.py"):
            (root / name).symlink_to(source.parent / name)
        path = root / "isolated_predictor.py"
        path.write_text(original.replace(needle, "            raise TimeoutError"))
        proc = subprocess.run([sys.executable, str(path), "--selftest"],
                              capture_output=True, text=True, timeout=55)
        print(f"mutant_timeout_reap_selftest_exit={proc.returncode} pass_banner={'自己テストOK' in proc.stdout}")
        (root / "fixture_worker.py").write_text(MODULE)
        replay = subprocess.run([sys.executable, "-c", """
import shutil, sys
sys.path.insert(0, sys.argv[1])
from isolated_predictor import make_isolated_predictor
p = make_isolated_predictor("fixture_worker:slow", sys.argv[1], .25)
try:
    p([], [], {})
except TimeoutError:
    print(f"mutant_child_alive_after_timeout={p._proc.poll() is None}")
finally:
    p.close()
    shutil.rmtree(p._cwd)
""", tmp], check=True, capture_output=True, text=True, timeout=8)
        print(replay.stdout.strip())


if __name__ == "__main__":
    cases = {fn.__name__: fn for fn in (provenance, order, ledger, worker, mutant)}
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=cases)
    cases[parser.parse_args().case]()
