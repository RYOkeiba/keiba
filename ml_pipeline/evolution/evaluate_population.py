"""集団評価（凍結スナップショットの探索側データで全個体を評価し、台帳に出力する）。

適応度は勝馬の対数損失の平均である。低いほど良い。
- 対数損失: -log(勝馬の勝率)。勝率が 0 に近いほど損失は大きくなる。
- 勝馬が不明なレース（finish_position == 1 が無い）は評価から除外し、
  ``n_races_skipped`` に数える。
- 出力は JSONL 台帳である。各行は1個体の評価記録であり、用途と制限を
  その行自体に明記する。
- T-026 ゲート未通過のため、結果は探索記録専用であり仮説採否には使わない。
- Lockbox（最終検証用の未使用データ）には絶対に触れない。``load_snapshot``
  が Lockbox を示す識別子・パスを拒否するほか、ここでも同じ検査をする。
- data/races は ML の学習・評価データとして使えないため拒否する。
"""

from __future__ import annotations

import argparse
import json
import math
import tempfile
from datetime import datetime, timezone
from pathlib import Path

try:
    from ml_pipeline.evolution.model_v1 import MODEL_VERSION, load_snapshot, predict_race
    from ml_pipeline.evolution.population import create_population
except ImportError:  # スクリプトとして直接実行する場合
    from model_v1 import MODEL_VERSION, load_snapshot, predict_race
    from population import create_population

EXPLORATION_ONLY_NOTE = (
    "T-026 ゲート未通過のため、結果は探索記録専用であり仮説採否には使わない。"
)
USAGE = "exploration_only"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _winner_id(race: dict) -> str | None:
    winners = [
        horse["horse_id"]
        for horse in race.get("horses", [])
        if isinstance(horse, dict) and horse.get("finish_position") == 1
    ]
    if not winners:
        return None
    if len(winners) > 1:
        raise ValueError(f"勝馬が複数あります: {race.get('race_id')}")
    return winners[0]


def evaluate_individual(individual, snapshot: dict, generated_at: str | None = None) -> dict:
    """1個体を評価し、台帳1行分の記録を返す。"""
    snapshot_id = snapshot.get("snapshot_id") if isinstance(snapshot, dict) else None
    if not isinstance(snapshot_id, str) or not snapshot_id:
        raise ValueError("snapshot_id が必要です。")
    if "lockbox" in snapshot_id.lower():
        raise ValueError("Lockbox は最終検証用のため、探索では使えません。")
    races = snapshot.get("races")
    if not isinstance(races, list) or not races:
        raise ValueError("races が必要です。")
    per_race = []
    skipped = 0
    for race in races:
        winner_id = _winner_id(race)
        if winner_id is None:
            skipped += 1
            continue
        result = predict_race(
            race,
            params=individual.params,
            snapshot_id=snapshot_id,
            generated_at=generated_at,
        )
        probability = next(
            (
                item["win_probability"]
                for item in result["predictions"]
                if item["horse_id"] == winner_id
            ),
            None,
        )
        if probability is None:
            raise ValueError(f"勝馬が予測に含まれていません: {winner_id}")
        per_race.append(
            {
                "race_id": race.get("race_id"),
                "winner_id": winner_id,
                "win_probability": probability,
                "log_loss": -math.log(max(probability, 1e-15)),
            }
        )
    if not per_race:
        raise ValueError("評価できるレースがありません。")
    fitness = sum(item["log_loss"] for item in per_race) / len(per_race)
    return {
        "record_type": "population_evaluation",
        "model_version": MODEL_VERSION,
        "snapshot_id": snapshot_id,
        "individual_id": individual.individual_id,
        "generation": individual.generation,
        "parent_id": individual.parent_id,
        "origin_id": individual.origin_id,
        "fitness_log_loss": fitness,
        "n_races": len(per_race),
        "n_races_skipped": skipped,
        "per_race": per_race,
        "usage": USAGE,
        "note": EXPLORATION_ONLY_NOTE,
        "lockbox": "not_used",
        "generated_at": generated_at or _now_iso(),
    }


def evaluate_population(snapshot: dict, population, generated_at: str | None = None) -> list[dict]:
    """全個体を評価し、適応度（対数損失）の昇順に並べた台帳を返す。"""
    records = [
        evaluate_individual(individual, snapshot, generated_at=generated_at)
        for individual in population
    ]
    records.sort(key=lambda record: (record["fitness_log_loss"], record["individual_id"]))
    for rank, record in enumerate(records, start=1):
        record["rank"] = rank
    return records


def write_ledger(records: list[dict], output_path: str | Path) -> str:
    text = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)
    Path(output_path).write_text(text, encoding="utf-8")
    return text


def _synthetic_snapshot() -> dict:
    """自己テスト用の合成スナップショット。実データは使わない。"""
    return {
        "snapshot_id": "synthetic-exploration-001",
        "races": [
            {
                "race_id": "race-01",
                "segment": "turf",
                "horses": [
                    {"horse_id": "horse-a", "features": {"speed_index": 1.0}, "place_rate_3": 0.40, "finish_position": 2},
                    {"horse_id": "horse-b", "features": {"speed_index": 0.9}, "place_rate_3": 0.35, "finish_position": 1},
                    {"horse_id": "horse-c", "features": {"speed_index": 0.7}, "place_rate_3": 0.45, "finish_position": 3},
                    {"horse_id": "horse-d", "features": {"speed_index": 0.5}, "place_rate_3": 0.30, "finish_position": 4},
                    {"horse_id": "horse-e", "features": {"speed_index": 0.3}, "place_rate_3": 0.10, "finish_position": 5},
                ],
            },
            {
                "race_id": "race-02",
                "segment": "dirt",
                "horses": [
                    {"horse_id": "horse-f", "features": {"speed_index": 0.8}, "place_rate_3": 0.25, "finish_position": 1},
                    {"horse_id": "horse-g", "features": {"speed_index": 0.6}, "place_rate_3": 0.20, "finish_position": 2},
                    {"horse_id": "horse-h", "features": {"speed_index": 0.4}, "place_rate_3": 0.15, "finish_position": 3},
                ],
            },
            {
                "race_id": "race-03",
                "segment": "turf",
                "horses": [
                    {"horse_id": "horse-i", "features": {"speed_index": 0.9}, "place_rate_3": 0.30, "finish_position": 3},
                    {"horse_id": "horse-j", "features": {"speed_index": 1.0}, "place_rate_3": 0.35, "finish_position": 1},
                    {"horse_id": "horse-k", "features": {"speed_index": 0.5}, "place_rate_3": 0.20, "finish_position": 2},
                    {"horse_id": "horse-l", "features": {"speed_index": 0.2}, "place_rate_3": 0.10, "finish_position": 4},
                ],
            },
        ],
    }


def selftest() -> None:
    snapshot = _synthetic_snapshot()
    population = create_population(size=10, seed=3)
    generated_at = "2026-12-02T00:00:00Z"
    records = evaluate_population(snapshot, population, generated_at=generated_at)
    assert len(records) == 10
    fitnesses = [record["fitness_log_loss"] for record in records]
    assert fitnesses == sorted(fitnesses), "台帳は適応度の昇順でなければならない"
    assert [record["rank"] for record in records] == list(range(1, 11))
    for record in records:
        assert record["usage"] == "exploration_only"
        assert "T-026" in record["note"]
        assert "仮説採否には使わない" in record["note"]
        assert record["lockbox"] == "not_used"
        assert record["n_races"] == 3
        assert record["fitness_log_loss"] > 0
        assert math.isfinite(record["fitness_log_loss"])
    second = evaluate_population(snapshot, population, generated_at=generated_at)
    assert records == second, "同じ入力では同じ台帳でなければならない"
    try:
        load_snapshot("lockbox-final.json")
    except ValueError:
        pass
    else:
        raise AssertionError("Lockbox のパスは拒否しなければならない")
    try:
        evaluate_individual(
            population[0],
            {"snapshot_id": "lockbox-final", "races": snapshot["races"]},
        )
    except ValueError:
        pass
    else:
        raise AssertionError("Lockbox の識別子は拒否しなければならない")
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "ledger.jsonl"
        write_ledger(records, output)
        lines = output.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 10
        loaded = [json.loads(line) for line in lines]
        assert loaded[0]["individual_id"] == records[0]["individual_id"]
        assert "T-026" in loaded[0]["note"]
    print("evaluate_population 自己テストOK（対数損失・順位・JSONL台帳・Lockbox拒否）")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="集団を評価し、台帳 JSONL を出力する。")
    parser.add_argument("--selftest", action="store_true", help="自己テストを実行する。")
    parser.add_argument("--snapshot", help="探索側スナップショット JSON のパス。")
    parser.add_argument("--output", help="台帳 JSONL の出力先。未指定なら標準出力。")
    parser.add_argument("--population-size", type=int, default=10, help="個体数。")
    parser.add_argument("--seed", type=int, default=0, help="集団生成の seed。")
    args = parser.parse_args(argv)
    if args.selftest:
        selftest()
        return 0
    if not args.snapshot:
        parser.error("--snapshot か --selftest が必要です。")
    snapshot = load_snapshot(args.snapshot)
    population = create_population(size=args.population_size, seed=args.seed)
    records = evaluate_population(snapshot, population)
    if args.output:
        write_ledger(records, args.output)
    else:
        for record in records:
            print(json.dumps(record, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
