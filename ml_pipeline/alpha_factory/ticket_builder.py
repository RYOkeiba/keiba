#!/usr/bin/env python3
"""Per-race ticket construction across all JRA bet types (research only).

Extends the win-only baseline: given per-horse model win probabilities and
whatever ticket odds are available, this module derives Plackett-Luce (PL)
probabilities for every bet type, scores each candidate ticket by expected
value, sizes stakes with fractional Kelly under a per-race budget cap, and
emits every selected ticket with a mandatory theory record (theory tag,
numeric evidence, model probability, falsification condition).  A ticket
without a theory record is never emitted.

Bet types: win, place, bracket_quinella is intentionally excluded (frame
numbers are a draw artifact, not horse information), quinella, exacta,
wide, trio, trifecta.

Probability model: Plackett-Luce over the model win probabilities.
  P(i 1st)            = p_i
  P(i 1st, j 2nd)     = p_i * p_j / (1 - p_i)
  P(ordered top3)     = PL product over the three positions
Marginals (place = top3, quinella = top2 pair, wide = both top3,
trio = top3 set) are exact sums over the relevant PL permutations, so the
identities sum(place)=3, sum(quinella)=1, sum(wide)=3, sum(trio)=1 and
sum(trifecta)=1 hold by construction (asserted in the selftest).

Odds: real ticket odds are used when supplied.  When a bet type has no
odds, fair odds are estimated from the *market* PL distribution and the
ticket is marked odds_source="market_model": its EV is then a model-vs-
market disagreement measure, which is exactly the research question, and
the ticket is flagged theoretical_only=True.

Race-structure rules (config, preregistered in PDCA#16):
  * concentrated field (top1 model prob >= 0.35): value is sought in
    place/wide coverage around the favorite, not in opposing it head-on.
  * diffuse field (top1 model prob < 0.20 and field >= 12): multi-horse
    types (trio/trifecta) become eligible.
  * trifecta/trio are never emitted for fields < 8.

This module constructs and scores tickets; it does not place bets, does
not approve production use, and its output is research-only until a
preregistered guardrail evaluation adopts a rule.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import sys

THEORY_VERSION = "ticket-builder-1.0"

DEFAULT_CONFIG = {
    "ev_threshold": 1.05,          # minimum model EV to select a ticket
    "kelly_fraction": 0.25,        # fractional Kelly for stake sizing
    "race_budget_units": 10.0,     # hard cap of stake units per race
    "min_ticket_units": 1.0,       # one unit = the smallest stake quantum
    "max_tickets_per_type": 6,
    "min_probability": 0.005,      # tickets below this model prob are noise
    "concentrated_top1": 0.35,     # structure rule thresholds
    "diffuse_top1": 0.20,
    "diffuse_min_field": 12,
    "multi_min_field": 8,
    "types": ["win", "place", "quinella", "exacta", "wide", "trio", "trifecta"],
}

FALSIFICATION = {
    "win": "Realised win hit rate over >=100 selected races falls below the "
           "lower bound of the 95% CI of the mean model probability.",
    "place": "Realised top-3 rate of selected place tickets falls below the "
             "95% CI lower bound of the mean model place probability.",
    "quinella": "Realised quinella ROI (payout-based) <= the popularity "
                "baseline ROI on the same race set.",
    "exacta": "Realised exacta ROI (payout-based) <= the popularity "
              "baseline ROI on the same race set.",
    "wide": "Realised wide ROI (payout-based) <= the popularity baseline "
            "ROI on the same race set.",
    "trio": "Realised trio ROI (payout-based) <= the popularity baseline "
            "ROI on the same race set.",
    "trifecta": "Realised trifecta ROI (payout-based) <= the popularity "
                "baseline ROI on the same race set.",
}

THEORY_TAG = {
    "win": "TB-WIN-EV: model win probability exceeds the market-implied "
           "probability enough that EV clears the threshold.",
    "place": "TB-PLACE-PL: PL top-3 probability is underpriced relative to "
             "the win market (coverage value, esp. in concentrated fields).",
    "quinella": "TB-QUINELLA-PL: PL top-2 pair probability is underpriced "
                "versus the pair's market fair odds.",
    "exacta": "TB-EXACTA-PL: ordered PL probability of this exact 1-2 "
              "finish is underpriced.",
    "wide": "TB-WIDE-PL: both horses' joint top-3 probability is "
            "underpriced; lower-variance pair coverage.",
    "trio": "TB-TRIO-PL: PL top-3 set probability is underpriced in a "
            "diffuse field where the win market is fragmented.",
    "trifecta": "TB-TRIFECTA-PL: ordered PL top-3 probability is "
                "underpriced in a diffuse field.",
}


def _normalise(probs: dict) -> dict:
    total = sum(probs.values())
    if total <= 0:
        raise ValueError("probabilities must sum to a positive value")
    return {h: p / total for h, p in probs.items()}


def pl_ordered(probs: dict, order: tuple) -> float:
    """PL probability of the exact finishing order prefix `order`."""
    remaining = 1.0
    out = 1.0
    for h in order:
        if remaining <= 0:
            return 0.0
        out *= probs[h] / remaining
        remaining -= probs[h]
    return out


def place_probabilities(probs: dict) -> dict:
    """P(horse finishes in the top 3) for each horse, exact PL sum."""
    horses = list(probs)
    out = {h: 0.0 for h in horses}
    for order in itertools.permutations(horses, 3):
        pr = pl_ordered(probs, order)
        if pr:
            for h in order:
                out[h] += pr
    return out


def pair_probabilities(probs: dict) -> dict:
    """Exact PL probabilities for quinella / exacta / wide per pair."""
    horses = list(probs)
    quinella, exacta, wide = {}, {}, {}
    for a, b in itertools.permutations(horses, 2):
        p_ab = probs[a] * probs[b] / (1.0 - probs[a]) if probs[a] < 1 else 0.0
        exacta[(a, b)] = p_ab
    for a, b in itertools.combinations(horses, 2):
        quinella[(a, b)] = exacta[(a, b)] + exacta[(b, a)]
    # wide: both in top3 = sum over ordered top-3 prefixes containing both
    wide = {pair: 0.0 for pair in quinella}
    for order in itertools.permutations(horses, 3):
        pr = pl_ordered(probs, order)
        if not pr:
            continue
        for pair in itertools.combinations(sorted(order), 2):
            wide[pair] += pr
    return {"quinella": quinella, "exacta": exacta, "wide": wide}


def triple_probabilities(probs: dict) -> dict:
    """Exact PL probabilities for trio (set) and trifecta (ordered)."""
    horses = list(probs)
    trifecta, trio = {}, {}
    for order in itertools.permutations(horses, 3):
        pr = pl_ordered(probs, order)
        trifecta[order] = pr
        key = tuple(sorted(order))
        trio[key] = trio.get(key, 0.0) + pr
    return {"trio": trio, "trifecta": trifecta}


def fair_odds(probability: float) -> float:
    return 1.0 / probability if probability > 0 else float("inf")


def kelly_fraction_units(probability: float, odds: float, config: dict) -> float:
    """Fractional-Kelly stake in units for decimal `odds` (payout/profit+1)."""
    b = odds - 1.0
    if b <= 0:
        return 0.0
    f = (b * probability - (1.0 - probability)) / b
    f = max(0.0, f) * config["kelly_fraction"]
    # stake units scale linearly with the Kelly fraction of a 100-unit roll
    return round(f * 100.0, 2)


def build_tickets(race: dict, config: dict | None = None) -> dict:
    """Build theory-tagged tickets for one race.

    race = {
      "race_id": str, "field_size": int (optional, inferred),
      "model_probs": {horse: win probability},
      "market_probs": {horse: win probability} (optional; defaults to
        normalised inverse win odds if "win_odds" is given),
      "odds": {  # optional, decimal odds per ticket
         "win": {horse: odds}, "place": {horse: odds},
         "quinella": {"a-b": odds}, "exacta": {"a>b": odds},
         "wide": {"a-b": odds}, "trio": {"a-b-c": odds},
         "trifecta": {"a>b>c": odds}},
    }
    """
    cfg = dict(DEFAULT_CONFIG)
    if config:
        cfg.update(config)
    model = _normalise({h: float(p) for h, p in race["model_probs"].items()})
    horses = sorted(model, key=lambda h: -model[h])
    field = int(race.get("field_size") or len(horses))
    if race.get("market_probs"):
        market = _normalise({h: float(p) for h, p in race["market_probs"].items()})
    elif race.get("win_odds"):
        market = _normalise({h: 1.0 / float(o) for h, o in race["win_odds"].items()})
    else:
        market = dict(model)
    odds_in = race.get("odds") or {}

    top1 = model[horses[0]]
    structure = (
        "concentrated" if top1 >= cfg["concentrated_top1"]
        else "diffuse" if (top1 < cfg["diffuse_top1"] and field >= cfg["diffuse_min_field"])
        else "standard"
    )

    place_p = place_probabilities(model)
    pairs = pair_probabilities(model)
    triples = triple_probabilities(model)
    market_place = place_probabilities(market)
    market_pairs = pair_probabilities(market)
    market_triples = triple_probabilities(market)

    def market_prob(kind, key):
        if kind == "win":
            return market[key]
        if kind == "place":
            return market_place[key]
        if kind in pairs:
            return market_pairs[kind][key]
        return market_triples[kind][key]

    def model_prob(kind, key):
        if kind == "win":
            return model[key]
        if kind == "place":
            return place_p[key]
        if kind in pairs:
            return pairs[kind][key]
        return triples[kind][key]

    def odds_key(kind, key):
        if kind in ("win", "place"):
            return key[0]
        if kind in ("quinella", "wide"):
            return "-".join(key)
        if kind in ("exacta",):
            return ">".join(key)
        if kind == "trio":
            return "-".join(key)
        return ">".join(key)

    candidates = []
    for kind in cfg["types"]:
        if kind in ("trio", "trifecta") and field < cfg["multi_min_field"]:
            continue
        if kind == "win":
            keys = [(h,) for h in horses]
            prob_of = lambda k: model[k[0]]
        elif kind == "place":
            keys = [(h,) for h in horses]
            prob_of = lambda k: place_p[k[0]]
        elif kind in pairs:
            keys = list(pairs[kind])
            prob_of = lambda k, kind=kind: pairs[kind][k]
        else:
            keys = list(triples[kind])
            prob_of = lambda k, kind=kind: triples[kind][k]
        for key in keys:
            p = prob_of(key)
            if p < cfg["min_probability"]:
                continue
            supplied = (odds_in.get(kind) or {}).get(odds_key(kind, key))
            if supplied:
                odds, source = float(supplied), "supplied"
            else:
                mp = market_prob(kind, key if len(key) > 1 else key[0])
                odds, source = fair_odds(mp), "market_model"
            ev = p * odds
            candidates.append({
                "bet_type": kind,
                "selection": list(key),
                "model_probability": round(p, 6),
                "market_probability": round(
                    market_prob(kind, key if len(key) > 1 else key[0]), 6),
                "odds": round(odds, 3),
                "odds_source": source,
                "theoretical_only": source != "supplied",
                "ev": round(ev, 4),
            })

    selected = []
    for kind in cfg["types"]:
        pool = [c for c in candidates
                if c["bet_type"] == kind and c["ev"] >= cfg["ev_threshold"]]
        # In concentrated fields, win tickets against the favorite are
        # structurally disfavoured: keep only the favorite's own win ticket.
        if kind == "win" and structure == "concentrated":
            pool = [c for c in pool if c["selection"][0] == horses[0]]
        pool.sort(key=lambda c: -c["ev"])
        for c in pool[: cfg["max_tickets_per_type"]]:
            units = kelly_fraction_units(
                c["model_probability"], c["odds"], cfg)
            if units < cfg["min_ticket_units"]:
                continue
            c = dict(c)
            c["stake_units"] = units
            c["theory"] = {
                "version": THEORY_VERSION,
                "tag": THEORY_TAG[kind],
                "evidence": {
                    "race_structure": structure,
                    "top1_model_probability": round(top1, 6),
                    "field_size": field,
                    "edge_vs_market": round(
                        c["model_probability"] - c["market_probability"], 6),
                    "ev_threshold": cfg["ev_threshold"],
                },
                "falsification": FALSIFICATION[kind],
            }
            selected.append(c)

    total = sum(c["stake_units"] for c in selected)
    if total > cfg["race_budget_units"]:
        scale = cfg["race_budget_units"] / total
        for c in selected:
            c["stake_units"] = round(c["stake_units"] * scale, 2)
        selected = [c for c in selected
                    if c["stake_units"] >= cfg["min_ticket_units"]]
        total = sum(c["stake_units"] for c in selected)

    return {
        "race_id": race.get("race_id"),
        "race_structure": structure,
        "field_size": field,
        "total_stake_units": round(total, 2),
        "tickets": selected,
        "note": "Research output only. Not a production betting instruction; "
                "adoption requires the preregistered guardrail evaluation "
                "(PDCA#16).",
    }


def run_selftest() -> int:
    probs = {f"H{i}": p for i, p in enumerate(
        [0.30, 0.22, 0.16, 0.11, 0.08, 0.06, 0.04, 0.03], start=1)}
    place = place_probabilities(probs)
    assert abs(sum(place.values()) - 3.0) < 1e-9, sum(place.values())
    pairs = pair_probabilities(probs)
    assert abs(sum(pairs["quinella"].values()) - 1.0) < 1e-9
    assert abs(sum(pairs["exacta"].values()) - 1.0) < 1e-9
    assert abs(sum(pairs["wide"].values()) - 3.0) < 1e-9, sum(pairs["wide"].values())
    triples = triple_probabilities(probs)
    assert abs(sum(triples["trio"].values()) - 1.0) < 1e-9
    assert abs(sum(triples["trifecta"].values()) - 1.0) < 1e-9
    # favourite has the highest place probability; PL ordering is monotone
    assert place["H1"] > place["H8"]
    race = {
        "race_id": "selftest-1",
        "model_probs": probs,
        "win_odds": {h: round(1.0 / (p * 1.25), 2) for h, p in probs.items()},
        "odds": {"win": {"H2": 6.0}},  # one supplied value ticket
    }
    out = build_tickets(race)
    assert out["race_structure"] == "standard"
    assert all("theory" in t and t["theory"]["falsification"] for t in out["tickets"])
    assert out["total_stake_units"] <= DEFAULT_CONFIG["race_budget_units"] + 1e-9
    supplied = [t for t in out["tickets"]
                if t["bet_type"] == "win" and t["selection"] == ["H2"]]
    assert supplied and supplied[0]["odds_source"] == "supplied"
    # small field: no trio/trifecta
    small = build_tickets({"race_id": "s", "model_probs":
                           {f"H{i}": 1 / 6 for i in range(1, 7)}})
    assert all(t["bet_type"] not in ("trio", "trifecta") for t in small["tickets"])
    print("ticket_builder selftest: PASS "
          f"(tickets={len(out['tickets'])}, total_units={out['total_stake_units']})")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--race-json", help="Path to one race JSON object.")
    args = parser.parse_args(argv)
    if args.selftest:
        return run_selftest()
    if args.race_json:
        with open(args.race_json, encoding="utf-8") as fh:
            race = json.load(fh)
        print(json.dumps(build_tickets(race), ensure_ascii=False, indent=2))
        return 0
    parser.error("one of --selftest or --race-json is required")
    return 2


if __name__ == "__main__":
    sys.exit(main())
