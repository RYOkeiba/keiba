"""進化型モデル層の接続点（モデル v1 の入出力インターフェース・変異・系統の台帳記録）。
モデル v1（決定的、Muse 実装）が到着したら、predict を差し替えるだけで接続できる。モデル v1 には依存しない。

- predict(race, params) -> dict:
    {"marks": {"◎": 馬番, "○": 馬番, "▲": 馬番, "★": 馬番},  # ★は上位3頭以外で3着内率最大
     "probs": {馬番: 勝率}, "model_version": str}
- 適応度: 対数損失（勝者の確率の対数）。的中率・収支は副次。
- 変異（spec: evolution-model.md 4節。方式と幅は固定）: 重み摂動 ×[0.9,1.1]、特徴量の追加・削除は1つ、セグメント重み ±0.2。
  乱数は (世代, 個体) の sha256 から決定的に導く。
- 系統（lineage.jsonl、追記のみ）: 個体ID、世代、親、変異、適応度。同じ (世代, 個体) の再記録は拒否（不変）。
"""
from __future__ import annotations
import hashlib
import json
import math
import random
from pathlib import Path

LINEAGE = Path(__file__).resolve().parent / "lineage.jsonl"
MODEL_VERSION_REQUIRED = True
MARK_ORDER = ("◎", "○", "▲", "★")


class InterfaceError(ValueError):
    pass


def validate_prediction(pred: dict, starters: set[int]) -> None:
    """予想の形を検査する（印は4つ、各1頭、出走馬のみ、確率は正規化済み）。"""
    marks = pred.get("marks", {})
    if set(marks) != set(MARK_ORDER):
        raise InterfaceError(f"印は {MARK_ORDER} の4つのみ: {sorted(marks)}")
    vals = list(marks.values())
    if len(set(vals)) != 4 or not set(vals) <= starters:
        raise InterfaceError("印の馬番が重複、または出走馬ではない")
    probs = {int(k): float(v) for k, v in pred.get("probs", {}).items()}
    if not probs or any(p < 0 for p in probs.values()) or abs(sum(probs.values()) - 1.0) > 1e-6:
        raise InterfaceError("確率が正規化されていない")
    if not pred.get("model_version"):
        raise InterfaceError("model_version が無い（版数の記録は必須）")


def log_loss(probs: dict[int, float], winner: int) -> float:
    p = probs.get(winner, 0.0)
    return -math.log(max(p, 1e-12))


def seed_for(generation: int, individual: str) -> int:
    return int(hashlib.sha256(f"{generation}:{individual}".encode()).hexdigest()[:12], 16)


def mutate(params: dict, generation: int, individual: str, features_pool: list[str]) -> tuple[dict, dict]:
    """決定的な変異（固定の方式と幅）。params = {'weights': {feat: w}, 'features': [..], 'segment_weights': {seg: w}}。"""
    rng = random.Random(seed_for(generation, individual))
    new = json.loads(json.dumps(params))
    kind = rng.choice(["weight", "feature", "segment"])
    if kind == "weight":
        feat = rng.choice(sorted(new["weights"]))
        factor = round(rng.uniform(0.9, 1.1), 6)
        new["weights"][feat] = round(new["weights"][feat] * factor, 9)
        detail = {"feature": feat, "factor": factor}
    elif kind == "feature":
        addable = [f for f in features_pool if f not in new["features"]]
        if addable and rng.random() < 0.5:
            f = rng.choice(addable); new["features"].append(f); new["weights"][f] = 0.0
            detail = {"add": f}
        else:
            f = rng.choice(sorted(new["features"])); new["features"].remove(f); new["weights"].pop(f, None)
            detail = {"remove": f}
    else:
        seg = rng.choice(sorted(new["segment_weights"]))
        delta = round(rng.uniform(-0.2, 0.2), 6)
        new["segment_weights"][seg] = round(new["segment_weights"][seg] + delta, 9)
        detail = {"segment": seg, "delta": delta}
    return new, {"kind": kind, "detail": detail, "seed": seed_for(generation, individual)}


def lineage_record(individual: str, generation: int, parent: str | None, mutation: dict,
                   fitness: dict, model_version: str, created_at: str) -> dict:
    return {"schema": 1, "individual": individual, "generation": generation, "parent": parent,
            "mutation": mutation, "fitness": fitness, "model_version": model_version, "created_at": created_at}


def append_lineage(path: Path, rec: dict) -> None:
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()] if path.exists() else []
    for r in rows:
        if (r["individual"], r["generation"]) == (rec["individual"], rec["generation"]):
            raise InterfaceError("同じ個体・世代の系統は再記録できない（不変）")
    if rec.get("fitness", {}).get("metric") != "logloss":
        raise InterfaceError("適応度の主指標は logloss")
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")


def selftest() -> None:
    import tempfile
    starters = {1, 2, 3, 4, 5, 6}
    good = {"marks": {"◎": 1, "○": 2, "▲": 3, "★": 4}, "probs": {u: 1 / 6 for u in starters}, "model_version": "stub-0"}
    validate_prediction(good, starters)
    for bad in (dict(good, marks={"◎": 1, "○": 1, "▲": 3, "★": 4}), dict(good, model_version=""),
                dict(good, probs={1: 0.5})):
        try:
            validate_prediction(bad, starters); raise AssertionError("不正な予想が受理された")
        except InterfaceError:
            pass
    assert abs(log_loss({1: 0.5}, 1) - math.log(2)) < 1e-12
    params = {"weights": {"odds": 1.0, "popularity": -0.5}, "features": ["odds", "popularity"],
              "segment_weights": {"G1": 1.0, "G3": 1.0}}
    m1, info1 = mutate(params, 1, "ind-03", ["draw", "weight"])
    m2, info2 = mutate(params, 1, "ind-03", ["draw", "weight"])
    assert m1 == m2 and info1 == info2, "変異は決定的"
    assert m1 != params, "完全コピー禁止（必ず変異する）"
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "lineage.jsonl"
        rec = lineage_record("ind-03", 1, "ind-00", info1, {"metric": "logloss", "value": 2.1, "n_races": 120},
                             "stub-0", "2026-12-03T00:00:00Z")
        append_lineage(p, rec)
        try:
            append_lineage(p, rec); raise AssertionError("同じ個体・世代の再記録が受理された")
        except InterfaceError:
            pass
        assert len(p.read_text(encoding="utf-8").splitlines()) == 1
    print("evolve_interface.py 自己テストOK（予想の検査・対数損失・決定的変異・完全コピー禁止・系統の不変）")


if __name__ == "__main__":
    selftest()
