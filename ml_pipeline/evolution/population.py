"""進化型集団の基盤（モデル v1 の大元を共有する10個体と変異）。

- ``create_population`` は同じ大元（``ORIGIN_ID``）を共有する10個体を作る。
  ``ind-01`` は大元そのまま、``ind-02`` から ``ind-10`` は大元から
  1回の変異で派生した第1世代である。
- ``mutate`` は複製時の変異である。必ず1種類以上の変更を加え、
  完全コピーは作らない。変異の内容は ``lineage`` に記録し、系統をたどれる。
- 変異の種類:
  1. ``parameter_perturbation``: 特徴量重みまたは temperature を ±5〜20% 摂動する。
  2. ``feature_add_or_remove``: 特徴量を1つ追加または削除する。
  3. ``segment_weight_change``: セグメント重みを ±5〜20% 変更する。
- 乱数は seed で固定した ``random.Random`` だけを使い、同じ親・同じ seed
  では必ず同じ子になる。モデル本体の予測には乱数を使わない。
"""

from __future__ import annotations

import argparse
import copy
import json
import random
from dataclasses import dataclass, field
from pathlib import Path

try:
    from ml_pipeline.evolution.model_v1 import CANDIDATE_FEATURES, ModelParams
except ImportError:  # スクリプトとして直接実行する場合
    from model_v1 import CANDIDATE_FEATURES, ModelParams

ORIGIN_ID = "model-v1-origin"
POPULATION_SIZE = 10
MUTATION_KINDS = (
    "parameter_perturbation",
    "feature_add_or_remove",
    "segment_weight_change",
)


@dataclass
class Individual:
    """集団の1個体。``lineage`` が変異の系統記録である。"""

    individual_id: str
    generation: int
    parent_id: str | None
    origin_id: str
    params: ModelParams
    lineage: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "individual_id": self.individual_id,
            "generation": self.generation,
            "parent_id": self.parent_id,
            "origin_id": self.origin_id,
            "params": self.params.to_dict(),
            "lineage": list(self.lineage),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Individual":
        return cls(
            individual_id=data["individual_id"],
            generation=data["generation"],
            parent_id=data.get("parent_id"),
            origin_id=data["origin_id"],
            params=ModelParams.from_dict(data["params"]),
            lineage=list(data.get("lineage", [])),
        )


def _signed_delta(rng: random.Random) -> float:
    """±0.05 から ±0.20 の摂動量を決定的に返す。"""
    delta = rng.uniform(0.05, 0.20)
    if rng.random() < 0.5:
        delta = -delta
    return round(delta, 6)


def mutate(
    parent: Individual,
    seed: int,
    kind: str | None = None,
    child_id: str | None = None,
) -> Individual:
    """親を複製し、1種類の変異を加えた子を返す。完全コピーは作らない。"""
    if kind is not None and kind not in MUTATION_KINDS:
        raise ValueError(f"不明な変異の種類です: {kind}")
    rng = random.Random(seed)
    chosen = kind or rng.choice(MUTATION_KINDS)
    new_params = copy.deepcopy(parent.params)
    new_params.seed = seed
    changes: dict = {}
    if chosen == "parameter_perturbation":
        if rng.random() < 0.8:
            name = rng.choice(sorted(new_params.feature_weights))
            old = new_params.feature_weights[name]
            delta = _signed_delta(rng)
            new_value = round(old * (1.0 + delta), 6)
            new_params.feature_weights[name] = new_value
            changes = {"target": name, "old": old, "new": new_value, "delta": delta}
        else:
            old = new_params.temperature
            delta = _signed_delta(rng)
            new_value = round(old * (1.0 + delta), 6)
            new_params.temperature = new_value
            changes = {
                "target": "temperature",
                "old": old,
                "new": new_value,
                "delta": delta,
            }
    elif chosen == "feature_add_or_remove":
        addable = [
            name for name in CANDIDATE_FEATURES if name not in new_params.feature_weights
        ]
        removable = sorted(new_params.feature_weights)
        if addable and (len(removable) <= 1 or rng.random() < 0.5):
            name = rng.choice(addable)
            weight = round(rng.uniform(0.1, 0.5), 6)
            new_params.feature_weights[name] = weight
            changes = {"added": name, "weight": weight}
        else:
            name = rng.choice(removable)
            old = new_params.feature_weights.pop(name)
            changes = {"removed": name, "old_weight": old}
    else:  # segment_weight_change
        name = rng.choice(sorted(new_params.segment_weights))
        old = new_params.segment_weights[name]
        delta = _signed_delta(rng)
        new_value = round(old * (1.0 + delta), 6)
        new_params.segment_weights[name] = new_value
        changes = {"target": name, "old": old, "new": new_value, "delta": delta}
    if new_params == parent.params:
        raise RuntimeError("変異がパラメータを変更しませんでした。")
    lineage = list(parent.lineage) + [
        {"kind": chosen, "seed": seed, "changes": changes}
    ]
    return Individual(
        individual_id=child_id
        or f"{parent.individual_id}-g{parent.generation + 1}-{seed}",
        generation=parent.generation + 1,
        parent_id=parent.individual_id,
        origin_id=parent.origin_id,
        params=new_params,
        lineage=lineage,
    )


def create_population(size: int = POPULATION_SIZE, seed: int = 0) -> list[Individual]:
    """同じ大元を共有する個体を ``size`` 個作る。既定は10個体。"""
    if size < 1:
        raise ValueError("size は 1 以上でなければなりません。")
    base = Individual(
        individual_id="ind-01",
        generation=0,
        parent_id=None,
        origin_id=ORIGIN_ID,
        params=ModelParams(seed=seed),
        lineage=[{"kind": "origin", "seed": seed, "changes": {"detail": "model v1 の大元"}}],
    )
    population = [base]
    for index in range(2, size + 1):
        population.append(mutate(base, seed=seed + index, child_id=f"ind-{index:02d}"))
    return population


def selftest() -> None:
    population = create_population(size=10, seed=42)
    assert len(population) == 10
    assert len({ind.individual_id for ind in population}) == 10, "個体IDは重複してはならない"
    assert all(ind.origin_id == ORIGIN_ID for ind in population), "全個体が同じ大元を共有しなければならない"
    distinct = {
        json.dumps(ind.params.to_dict(), sort_keys=True) for ind in population
    }
    assert len(distinct) > 1, "初期集団は大元の派生で多様でなければならない"
    parent = population[0]
    for seed in range(100, 105):
        child = mutate(parent, seed=seed)
        assert child.params != parent.params, "完全コピーは禁止"
        assert child.parent_id == parent.individual_id
        assert child.origin_id == parent.origin_id
        assert child.generation == parent.generation + 1
        assert child.lineage[-1]["kind"] in MUTATION_KINDS
        assert child.lineage[-1]["seed"] == seed
    first = mutate(parent, seed=7)
    second = mutate(parent, seed=7)
    assert first == second, "同じ親・同じ seed では同じ子でなければならない"
    for kind in MUTATION_KINDS:
        child = mutate(parent, seed=11, kind=kind)
        assert child.lineage[-1]["kind"] == kind
        assert child.params != parent.params
    print("population 自己テストOK（10個体・同じ大元・変異3種・完全コピーなし）")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="進化型集団を作る。")
    parser.add_argument("--selftest", action="store_true", help="自己テストを実行する。")
    parser.add_argument("--size", type=int, default=POPULATION_SIZE, help="個体数。")
    parser.add_argument("--seed", type=int, default=0, help="集団生成の seed。")
    parser.add_argument("--output", help="集団 JSON の出力先。未指定なら標準出力。")
    args = parser.parse_args(argv)
    if args.selftest:
        selftest()
        return 0
    population = create_population(size=args.size, seed=args.seed)
    text = json.dumps(
        [ind.to_dict() for ind in population], ensure_ascii=False, indent=2
    )
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
