"""One frozen odds-free baseline, 72 preregistered virtual research hypotheses."""
from __future__ import annotations
import argparse
import copy
import itertools
import json
import math
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from .lockbox import load_exploration, split, encode
from .guillotine import metrics, adjudicate, advance

FILTERS = {"all", "turf", "dirt", "graded"}
RULES = {"all", "top1", "top2"}


def number(value, default=0.):
    try:
        value = float(value)
        return value if math.isfinite(value) else default
    except (TypeError, ValueError):
        return default


def ordered(races):
    return sorted(races.items(), key=lambda item: (item[1]["race_date"], item[0]))


def entrants(race):
    # Stable pre-race identity; never use the result-table order for tie breaking.
    horses = sorted(race.get("horses", []), key=lambda h: str(h.get("horse_id") or ""))
    ids = [h.get("horse_id") for h in horses]
    return horses if len(horses) >= 2 and all(ids) and len(ids) == len(set(ids)) else []


def vector(race, horse, horse_hist, jockey_hist):
    """Explicit allowlist: prior results, draw, carried weight, distance/surface only."""
    n, wins, ranks = horse_hist.get(horse["horse_id"], (0., 0., 0.))
    jn, jwins = jockey_hist.get(horse.get("jockey_id"), (0., 0.))
    return [math.log1p(n), (wins+1)/(n+5), (ranks+.5)/(n+1),
            (jwins+1)/(jn+10), number(horse.get("draw"), 4.)/8,
            number(horse.get("weight_kg"), 55.)/60,
            number(race.get("distance_m"), 1600.)/2000,
            float(race.get("surface") in ("芝", "turf"))]


def update_history(horses, hh, jh):
    for h in horses:
        finish = number(h.get("finish_position"), -1)
        if finish <= 0:
            continue
        hid, jid = h["horse_id"], h.get("jockey_id")
        n, w, r = hh.get(hid, (0., 0., 0.))
        hh[hid] = (n+1, w+(finish == 1), r+finish/len(horses))
        if jid:
            n, w = jh.get(jid, (0., 0.))
            jh[jid] = (n+1, w+(finish == 1))


def softmax_group(scores, starts):
    lengths = np.diff(np.r_[starts, len(scores)])
    exp = np.exp(scores - np.repeat(np.maximum.reduceat(scores, starts), lengths))
    return exp / np.repeat(np.add.reduceat(exp, starts), lengths)


def baseline(races):
    """Train on earliest 60% of dates, freeze histories and weights for holdout.
    No holdout result or market data enters model input, even as earlier history.
    """
    items = ordered(races)
    days = sorted({r["race_date"] for _, r in items})
    if len(days) < 5:
        raise ValueError("insufficient dates")
    boundary = days[int(.6*len(days))]
    hh, jh = {}, {}
    xs, ys, starts = [], [], []
    for day, group in itertools.groupby(items, key=lambda item: item[1]["race_date"]):
        if day >= boundary:
            break
        day_horses = []
        for _, race in group:
            hs = entrants(race)
            if not hs:
                continue
            y = [float(number(h.get("finish_position"), -1) == 1) for h in hs]
            # Skip incomplete/dead-heat training races, without altering prediction features.
            if sum(y) != 1 or any(number(h.get("finish_position"), -1) <= 0 for h in hs):
                continue
            starts.append(len(xs))
            xs.extend(vector(race, h, hh, jh) for h in hs)
            ys.extend(y)
            day_horses.append(hs)
        # Same-day results are never visible to training features.
        for hs in day_horses:
            update_history(hs, hh, jh)
    if len(starts) < 2:
        raise ValueError("insufficient training races")
    x, y = np.asarray(xs), np.asarray(ys)
    starts = np.asarray(starts)
    mean, sd = x.mean(axis=0), x.std(axis=0)
    sd = np.where(sd < 1e-8, 1., sd)
    x = (x-mean)/sd
    w = np.zeros(x.shape[1])
    for _ in range(120):
        p = softmax_group(x @ w, starts)
        w -= .08 * (x.T @ (p-y)/len(starts) + .05*w)
    out = []
    for rid, race in items:
        if race["race_date"] < boundary:
            continue
        hs = entrants(race)
        if not hs:
            continue
        features = np.asarray([vector(race, h, hh, jh) for h in hs])
        scores = ((features-mean)/sd) @ w
        p = np.exp(scores-scores.max())
        p /= p.sum()
        out.append((rid, race, hs, p.tolist()))
    return out, boundary


def candidate_selections(predictions, hypothesis):
    choices = []
    for rid, race, hs, ps in predictions:
        filt = hypothesis["filter"]
        if filt == "turf" and race.get("surface") not in ("芝", "turf"):
            continue
        if filt == "dirt" and race.get("surface") not in ("ダ", "ダート", "dirt"):
            continue
        if filt == "graded" and race.get("grade") not in ("G1", "G2", "G3", "GI", "GII", "GIII"):
            continue
        odds = [number(h.get("odds"), -1) for h in hs]
        if any(o < 1 for o in odds):
            continue
        q = np.asarray([1/o for o in odds])
        q /= q.sum()
        ix = sorted((i for i, p in enumerate(ps) if p-q[i] >= hypothesis["threshold"]),
                    key=lambda i: (-(ps[i]-q[i]), str(hs[i]["horse_id"])))
        rule = hypothesis["rule"]
        if rule != "all":
            ix = ix[:int(rule[-1])]
        choices.extend((rid, hs[i]["horse_id"], odds[i]) for i in ix)
    return choices


def settled_outcomes(predictions):
    # Only after decisions are frozen: missing results and dead heats excluded from
    # historical proxy settlement, never used to choose a horse.
    outcome = {}
    excluded = 0
    for rid, _, hs, _ in predictions:
        finishes = [number(h.get("finish_position"), -1) for h in hs]
        if finishes.count(1.) != 1 or any(f <= 0 for f in finishes):
            excluded += 1
            continue
        outcome.update({(rid, h["horse_id"]): f == 1 for h, f in zip(hs, finishes)})
    return outcome, excluded


def prediction_signature(predictions):
    return [(rid, [h["horse_id"] for h in hs], ps) for rid, _, hs, ps in predictions]


def leak_audit(races, predictions, boundary, hypotheses):
    # Perturb all evaluation outcomes (not just a single winner).
    changed = copy.deepcopy(races)
    for race in changed.values():
        if race["race_date"] >= boundary:
            for i, h in enumerate(reversed(race.get("horses", []))):
                h.update(finish_position=i+1, finish_time_sec=-999,
                         time_diff_sec=999, last_3f_sec=999, passage="99-99",
                         popularity=99)
            race["horses"].reverse()
    altered, b = baseline(changed)
    if b != boundary or prediction_signature(altered) != prediction_signature(predictions):
        raise RuntimeError("future-result leakage")
    for h in hypotheses:
        if candidate_selections(predictions, h) != candidate_selections(altered, h):
            raise RuntimeError("future result changed selection")
    # Separate market-invariance test for both train and evaluation.
    for race in changed.values():
        for h in race.get("horses", []):
            h.update(odds=999, popularity=1)
    altered, _ = baseline(changed)
    if prediction_signature(altered) != prediction_signature(predictions):
        raise RuntimeError("odds/popularity leakage into baseline")


def grid(config, index):
    batches = config["threshold_batches"]
    if len(batches) != 3 or not 0 <= index < 3:
        raise ValueError("exactly three preregistered batches required")
    filters, rules = config["filters"], config["rules"]
    if set(filters) != FILTERS or set(rules) != RULES:
        raise ValueError("unexpected filter or rule")
    all_thresholds = [float(t) for ts in batches for t in ts]
    if len(set(all_thresholds)) != len(all_thresholds) or any(
            not math.isfinite(t) or not 0 <= t <= 1 for t in all_thresholds):
        raise ValueError("duplicate or invalid thresholds")
    hypotheses = [dict(filter=f, threshold=float(t), rule=r)
                  for f, t, r in itertools.product(filters, batches[index], rules)]
    if not 50 <= len(hypotheses) <= 100 or len({tuple(h.values()) for h in hypotheses}) != len(hypotheses):
        raise ValueError("batch must contain 50–100 unique hypotheses")
    return hypotheses


def evaluate(task):
    hypothesis, choices, outcome, n_boot = task
    bets = [(rid, odds if outcome[(rid, hid)] else 0.)
            for rid, hid, odds in choices if (rid, hid) in outcome]
    return dict(hypothesis=hypothesis, **metrics(bets, bootstraps=n_boot))


def run(directory, config, previous, workers=2, bootstraps=4999):
    races, manifest = load_exploration(directory)
    snapshot = manifest["snapshot_sha256"]
    config_sha = __import__("hashlib").sha256(encode(config)).hexdigest()
    key = snapshot + ":" + config_sha + ":" + manifest["cutoff"]
    if previous and previous.get("research_key") != key:
        # A changed dataset/config needs an independently reviewed new family.
        raise ValueError("snapshot/config changed; explicitly archive previous state before new family")
    state = previous.get("state", {}) if previous else {}
    idx = int(state.get("completed_batches", 0))
    if idx >= 3:
        return {**previous, "execution": "SKIPPED_COMPLETED_FAMILY"}
    hypotheses = grid(config, idx)
    predictions, boundary = baseline(races)
    leak_audit(races, predictions, boundary, hypotheses)
    outcome, excluded = settled_outcomes(predictions)
    tasks = [(h, candidate_selections(predictions, h), outcome, bootstraps) for h in hypotheses]
    with ProcessPoolExecutor(max_workers=max(1, min(4, workers))) as pool:
        results = adjudicate(list(pool.map(evaluate, tasks)))
    survivors = sum(r["verdict"] == "SURVIVOR" for r in results)
    return dict(schema=1, research_key=key, snapshot_sha256=snapshot, cutoff=manifest["cutoff"],
                batch=idx+1, n_hypotheses=len(results), n_survivors=survivors,
                state=advance(state, survivors), execution="COMPLETE",
                baseline="frozen_odds_free_softmax_v1", holdout_start=boundary,
                odds_basis="historical_final_odds_proxy_NOT_live", production_approved=False,
                leakage_audit="PASS", n_evaluation_races=len(predictions),
                excluded_settlement_races=excluded, results=results)


def read_config(path):
    path = Path(path)
    if path.suffix.lower() == ".json":
        return json.loads(path.read_text())
    if path.suffix.lower() in (".yaml", ".yml"):
        import yaml
        return yaml.safe_load(path.read_text())
    raise ValueError("expected YAML or JSON")


def selftest():
    # 240 synthetic horse rows, no data/network access.
    races = {}
    for i in range(80):
        day = (date(2025, 6, 1)+timedelta(days=i)).isoformat()
        races[str(i)] = dict(race_date=day, surface="芝" if i%2 else "ダ",
                             grade="G3", distance_m=1600, horses=[
            dict(horse_id=str(j), jockey_id=str(j), draw=j+1, weight_kg=55,
                 finish_position=(j+i)%3+1, odds=3.0+j) for j in range(3)])
    config = dict(filters=["all","turf","dirt","graded"], rules=["all","top1","top2"],
                  threshold_batches=[[.001+.001*(i*6+j) for j in range(6)] for i in range(3)])
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        (p/"source.json").write_bytes(encode(races))
        split(p/"source.json", "2025-08-15", p/"exploration", p/"lockbox")
        output = run(p/"exploration", config, {}, workers=2, bootstraps=99)
        assert output["n_hypotheses"] == 72 and output["leakage_audit"] == "PASS"
        assert output["n_survivors"] == 0 and output["state"]["zero_streak"] == 1
        assert all(r["verdict"] == "KILLED" for r in output["results"])
    print("batch_runner selftest PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--exploration-dir")
    parser.add_argument("--config")
    parser.add_argument("--previous")
    parser.add_argument("--output")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    if args.selftest:
        selftest()
    elif all((args.exploration_dir, args.config, args.output)):
        previous = json.loads(Path(args.previous).read_text()) if args.previous else {}
        result = run(args.exploration_dir, read_config(args.config), previous, args.workers)
        Path(args.output).write_bytes(encode(result))
    else:
        parser.error("provide exploration-dir, config, output or --selftest")
