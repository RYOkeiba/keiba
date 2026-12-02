"""Exploration-only statistical screening. No candidate is production-approved."""
from __future__ import annotations
import argparse
import math
from collections import defaultdict
import numpy as np

MIN_BETS = 100
MIN_RACES = 30
BOOTSTRAPS = 4999
# Three preregistered batches per immutable snapshot; Holm within each family.
ALPHA = 0.05 / 3


def metrics(bets, seed=20261201, bootstraps=BOOTSTRAPS):
    """Each bet is (race_id, gross payout per unit stake), including losses."""
    groups = defaultdict(list)
    for rid, payout in bets:
        if not math.isfinite(payout) or payout < 0:
            raise ValueError("invalid payout")
        groups[rid].append(float(payout))
    n = len(bets)
    out = dict(n=n, n_races=len(groups), roi=None, trimmed_roi=None,
               ci95=None, p=1.0)
    if not n:
        return out
    values = sorted(v for vs in groups.values() for v in vs)
    k = math.ceil(n * .01)
    roi = float(np.mean(values))
    out.update(roi=roi, trimmed_roi=float(np.mean(values[:-k])) if n > k else None)
    if n < MIN_BETS or len(groups) < MIN_RACES:
        return out
    counts = np.array([len(v) for v in groups.values()])
    sums = np.array([sum(v) for v in groups.values()])
    # Race-cluster bootstrap, preserving within-race dependence.
    rng = np.random.default_rng(seed)
    draws = []
    for i in range(0, bootstraps, 64):
        ids = rng.integers(0, len(groups), (min(64, bootstraps-i), len(groups)))
        draws.extend((sums[ids].sum(axis=1) / counts[ids].sum(axis=1)).tolist())
    draws = np.asarray(draws)
    lo, hi = np.quantile(draws, [.025, .975])
    # Approximate one-sided centered-bootstrap test of H0: gross ROI <= 1.
    p = (1 + int(np.sum(draws - roi >= roi - 1))) / (bootstraps + 1)
    if roi <= 1:
        p = 1.0
    out.update(ci95=[float(lo), float(hi)], p=float(p))
    return out


def holm(pvalues):
    """Familywise error control, valid for dependent hypotheses given valid p-values."""
    m = len(pvalues)
    adjusted = [1.] * m
    previous = 0.
    for rank, idx in enumerate(sorted(range(m), key=lambda i: pvalues[i])):
        previous = max(previous, min(1., (m-rank)*pvalues[idx]))
        adjusted[idx] = previous
    return adjusted


def adjudicate(results):
    adjusted = holm([r["p"] for r in results])
    for row, p in zip(results, adjusted):
        gates = dict(min_bets=row["n"] >= MIN_BETS,
                     min_races=row["n_races"] >= MIN_RACES,
                     trimmed_roi=row["trimmed_roi"] is not None and row["trimmed_roi"] > 1.,
                     ci_lower=row["ci95"] is not None and row["ci95"][0] > 1.,
                     multiplicity=p <= ALPHA)
        row.update(p_adjusted=p, gates=gates,
                   verdict="SURVIVOR" if all(gates.values()) else "KILLED")
    return results


PROMOTION_MIN_UNIQUE_RACES = 100  # 昇格用の下限（記録用 MIN_RACES=30 とは別）


def promotion_gate(n_unique_races, p_holm):
    """昇格判定（P0-4）: ユニークレース ≥ 100 AND Holm 補正後 p ≤ ALPHA の両方が必要（AND）。
    どちらか一方でも満たさなければ不合格。p_holm が無い（None）場合も不合格。"""
    if n_unique_races is None or n_unique_races < PROMOTION_MIN_UNIQUE_RACES:
        return False
    return p_holm is not None and p_holm <= ALPHA


def advance(state, survivors):
    streak = int(state.get("zero_streak", 0)) + 1 if not survivors else 0
    completed = int(state.get("completed_batches", 0)) + 1
    return dict(completed_batches=completed, zero_streak=streak,
                DATA_EXHAUSTED=streak >= 3,
                status="DATA_EXHAUSTED" if streak >= 3 else
                       "REVIEW_REQUIRED" if completed >= 3 else "BATCH_COMPLETE")


def selftest():
    assert np.allclose(holm([.01, .03, .04]), [.03, .06, .06])
    good = metrics([(str(i), 2.) for i in range(120)], bootstraps=999)
    poor = metrics([(str(i), 0.) for i in range(120)], bootstraps=999)
    short = metrics([(str(i), 10.) for i in range(99)])
    spike = metrics([(str(i), 1000. if i == 0 else 0.) for i in range(120)], bootstraps=999)
    assert [x["verdict"] for x in adjudicate([good, poor, short, spike])] == [
        "SURVIVOR", "KILLED", "KILLED", "KILLED"]
    s = {}
    for _ in range(3):
        s = advance(s, 0)
    assert s["DATA_EXHAUSTED"]
    assert advance({"zero_streak": 2, "completed_batches": 2}, 1)["zero_streak"] == 0
    # P0-4: AND ゲートの受理/棄却（100未満は有意でも不合格、100以上でも Holm 非有意は不合格）
    assert promotion_gate(99, 0.0) is False, "100未満は有意でも棄却"
    assert promotion_gate(100, ALPHA * 2) is False, "Holm非有意は100以上でも棄却"
    assert promotion_gate(100, ALPHA) is True, "境界（100かつ p=ALPHA）は受理"
    assert promotion_gate(500, None) is False, "p 値なしは棄却"
    print("guillotine selftest PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true", required=True)
    parser.parse_args()
    selftest()
