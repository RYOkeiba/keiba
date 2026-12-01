"""Split a frozen historical snapshot; search receives ONLY exploration files."""
from __future__ import annotations
import argparse
import hashlib
import json
import tempfile
from datetime import date
from pathlib import Path


class LockboxViolation(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise LockboxViolation(message)


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def race_date(race):
    value = race["race_date"]
    parsed = date.fromisoformat(value)
    require(value == parsed.isoformat(), "noncanonical date")
    return parsed


def split(source, cutoff, exploration_dir, lockbox_dir):
    """Trusted preparation process only; never call from search job."""
    source, e, l = map(Path, (source, exploration_dir, lockbox_dir))
    e, l = e.resolve(), l.resolve()
    require(e != l and e not in l.parents and l not in e.parents,
            "exploration and lockbox directories must be disjoint")
    raw = source.read_bytes()
    races = json.loads(raw)
    require(isinstance(races, dict) and bool(races), "invalid historical cache")
    boundary = date.fromisoformat(cutoff)
    exploration, lockbox = {}, {}
    for rid, race in races.items():
        (exploration if race_date(race) < boundary else lockbox)[rid] = race
    require(bool(exploration) and bool(lockbox), "both partitions must be nonempty")
    e.mkdir(parents=True, exist_ok=False)
    l.mkdir(parents=True, exist_ok=False)
    payload = encode(exploration)
    (e / "exploration.json").write_bytes(payload)
    (e / "manifest.json").write_bytes(encode({
        "schema": 1, "purpose": "exploration", "cutoff": cutoff,
        "snapshot_sha256": digest(raw), "exploration_sha256": digest(payload),
        "n_races": len(exploration)
    }))
    (l / "lockbox.json").write_bytes(encode(lockbox))


def load_exploration(directory, filename="exploration.json"):
    """Allowlist paths, reject symlinks and verify every row before returning."""
    root = Path(directory)
    require(not root.is_symlink() and root.name == "exploration",
            "only the exploration directory may be opened")
    require(filename == "exploration.json", "lockbox/path access denied")
    root = root.resolve()
    require({p.name for p in root.iterdir()} == {"manifest.json", "exploration.json"},
            "unexpected files in exploration boundary")
    for name in ("manifest.json", filename):
        p = root / name
        require(p.is_file() and not p.is_symlink() and p.resolve().parent == root,
                "unsafe input path")
    manifest = json.loads((root / "manifest.json").read_bytes())
    require(manifest["schema"] == 1 and manifest["purpose"] == "exploration",
            "wrong partition")
    data = (root / filename).read_bytes()
    require(digest(data) == manifest["exploration_sha256"], "digest mismatch")
    rows = json.loads(data)
    boundary = date.fromisoformat(manifest["cutoff"])
    require(isinstance(rows, dict) and len(rows) == manifest["n_races"] and bool(rows),
            "invalid partition count")
    require(all(race_date(r) < boundary for r in rows.values()), "lockbox date detected")
    return rows, manifest


def selftest():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        source = p / "source.json"
        source.write_bytes(encode({"old": {"race_date": "2025-09-30"},
                                   "new": {"race_date": "2025-10-01"}}))
        e, l = p / "exploration", p / "lockbox"
        split(source, "2025-10-01", e, l)
        assert set(load_exploration(e)[0]) == {"old"}
        assert set(json.loads((l / "lockbox.json").read_bytes())) == {"new"}
        for directory, name in [(l, "lockbox.json"), (e, "../lockbox/lockbox.json")]:
            try:
                load_exploration(directory, name)
            except LockboxViolation:
                pass
            else:
                raise AssertionError("lockbox opened")
        bad = encode({"new": {"race_date": "2025-10-01"}})
        (e / "exploration.json").write_bytes(bad)
        m = json.loads((e / "manifest.json").read_bytes())
        m["exploration_sha256"] = digest(bad)
        (e / "manifest.json").write_bytes(encode(m))
        try:
            load_exploration(e)
        except LockboxViolation:
            pass
        else:
            raise AssertionError("future row accepted")
    print("lockbox selftest PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--source")
    parser.add_argument("--cutoff")
    parser.add_argument("--exploration-dir")
    parser.add_argument("--lockbox-dir")
    args = parser.parse_args()
    if args.selftest:
        selftest()
    elif all((args.source, args.cutoff, args.exploration_dir, args.lockbox_dir)):
        split(args.source, args.cutoff, args.exploration_dir, args.lockbox_dir)
    else:
        parser.error("provide split arguments or --selftest")
