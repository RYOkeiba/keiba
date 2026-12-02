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


def _finite(x, name):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
        raise ValueError(f"{name} は有限の数に限る（指定={x!r}）")
    return float(x)


def promotion_gate(race_ids, mean_diff, ci95_upper, p_holm) -> bool:
    """統合の昇格判定（AND）: ユニークレース数 ≥ 100 かつ 平均対数損失差 < 0 かつ 95%CI上限 < 0 かつ Holm 補正後 p ≤ ALPHA。
    レース数は数値の受け渡しではなく、渡された race_id 集合から本関数が独立に数える（重複は1件として数える）。
    不正値（race_id が空でない文字列でない・非反復・bool・NaN・無限大・負の p・[0,1] 外の p）は判定前に ValueError で拒否する。
    記録用の最小標本 MIN_RACES=30 とは別の判定用下限。"""
    if isinstance(race_ids, (str, bytes, dict)) or not hasattr(race_ids, "__iter__"):
        raise ValueError("race_ids は race_id の反復可能な集合に限る")
    ids = list(race_ids)
    if any(type(x) is not str or not x.strip() for x in ids):
        raise ValueError("race_id は空でない文字列に限る")
    n_unique = len(set(ids))
    mean = _finite(mean_diff, "平均対数損失差")
    ci_hi = _finite(ci95_upper, "95%CI上限")
    p = _finite(p_holm, "Holm 補正後 p")
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"p 値は [0,1] に限る（指定={p!r}）")
    return (n_unique >= PROMOTION_MIN_UNIQUE_RACES and mean < 0.0 and ci_hi < 0.0 and p <= ALPHA)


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
    # 統合 AND ゲート（race_id 集合から独立に数える）
    ids100 = [f"r{i:04d}" for i in range(100)]
    assert promotion_gate(ids100, -0.2, -0.05, ALPHA) is True, "境界（100・全条件満たす）は受理"
    assert promotion_gate(ids100[:99], -0.2, -0.05, 0.0) is False, "100未満は有意でも棄却"
    assert promotion_gate(ids100 + ids100[:50], -0.2, -0.05, 0.0) is True, "重複 race_id は1件として数える（100のまま）"
    assert promotion_gate(ids100[:50] + ids100[:50], -0.2, -0.05, 0.0) is False, "重複を含めても一意数が100未満なら棄却"
    assert promotion_gate(ids100, -0.2, -0.05, ALPHA * 2) is False, "Holm非有意は棄却"
    assert promotion_gate(ids100, -0.2, 0.01, 0.0) is False, "CI上限が0以上は棄却"
    assert promotion_gate(ids100, 0.1, -0.05, 0.0) is False, "平均対数損失差が0以上は棄却"
    bad_cases = [dict(race_ids=ids100[:1] + [""]), dict(race_ids=[1, 2]), dict(race_ids="abc"),
                 dict(race_ids=ids100, mean_diff=float("nan")), dict(race_ids=ids100, ci95_upper=float("inf")),
                 dict(race_ids=ids100, p_holm=-0.01), dict(race_ids=ids100, p_holm=float("nan")),
                 dict(race_ids=ids100, p_holm=1.5), dict(race_ids=ids100, mean_diff=True)]
    for bad in bad_cases:
        kw = dict(race_ids=ids100, mean_diff=-0.2, ci95_upper=-0.05, p_holm=0.0)
        kw.update(bad)
        try:
            promotion_gate(**kw)
        except ValueError:
            continue
        raise AssertionError(f"不正値が通った: {bad}")
    print("guillotine selftest PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true", required=True)
    parser.parse_args()
    selftest()
