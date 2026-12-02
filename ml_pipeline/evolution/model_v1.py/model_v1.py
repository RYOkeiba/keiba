"""決定的モデル v1（Phase 2 の重い実装・第1弾）。

公開データのスナップショットを入力に、能力レーティングから
Plackett-Luce 型の勝率を計算し、規則で印を付ける決定的なモデル。

不変条件:
- 同じ入力・同じ生成時刻では必ず同じ出力になる。予測に乱数は使わない。
  ``ModelParams.seed`` は再現性の記録用であり、予測計算には影響しない。
- 凍結対象（methodology/・data/races/・scripts/・race_db.py）は読まない。
- Lockbox（最終検証用の未使用データ）は読まない。``load_snapshot`` は
  Lockbox を示す識別子・パスを拒否する。
- ``finish_position`` は評価専用であり、予測には使わない（リーク防止）。

スナップショット形式（JSON）:
    {
      "snapshot_id": "探索側スナップショットの識別子",
      "races": [
        {
          "race_id": "レース識別子",
          "segment": "turf" または "dirt"（任意）,
          "horses": [
            {
              "horse_id": "馬の識別子",
              "features": {"speed_index": 1.0, ...},
              "place_rate_3": 0.35,       # 3着内率（任意）
              "finish_position": 1         # 実績。評価専用（任意）
            }
          ]
        }
      ]
    }

印の規則（同点は確率の降順、次に horse_id の昇順で決定的に解消する）:
- ◎○▲: 勝率の上位3頭（順に ◎・○・▲）。
- ★: 上位3頭以外で 3着内率が最大の馬。3着内率が無い馬しかいなければ付かない。
- △: ★を除く残りの馬のうち、3着内率が 0.20 以上で上位2頭まで。
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

MODEL_VERSION = "v1"
MODEL_NAME = "model-v1"

# 既定の特徴量重み。スナップショットに無い特徴量は 0.0 として扱う。
DEFAULT_FEATURE_WEIGHTS = {
    "speed_index": 1.0,
    "recent_form": 0.8,
    "class_level": 0.6,
    "distance_fit": 0.5,
    "course_fit": 0.4,
    "jockey_rate": 0.3,
    "trainer_rate": 0.3,
}

# 集団の変異で増減できる特徴量の候補。既定重みに無いものも含む。
CANDIDATE_FEATURES = (
    "speed_index",
    "recent_form",
    "class_level",
    "distance_fit",
    "course_fit",
    "jockey_rate",
    "trainer_rate",
    "pace_fit",
    "weight_change",
)

DEFAULT_SEGMENT_WEIGHTS = {"turf": 1.0, "dirt": 1.0}

# △を付ける3着内率の下限。
DELTA_MIN_PLACE_RATE = 0.20


@dataclass
class ModelParams:
    """モデル v1 のパラメータ。決定性を保つため乱数は含まない。"""

    feature_weights: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_FEATURE_WEIGHTS)
    )
    temperature: float = 1.0
    segment_weights: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_SEGMENT_WEIGHTS)
    )
    seed: int = 0

    def __post_init__(self) -> None:
        if not self.feature_weights:
            raise ValueError("feature_weights が空です。")
        if self.temperature <= 0:
            raise ValueError("temperature は正の値でなければなりません。")
        for name, weight in list(self.feature_weights.items()) + list(
            self.segment_weights.items()
        ):
            if not isinstance(weight, (int, float)) or isinstance(weight, bool):
                raise ValueError(f"重み {name} は数値でなければなりません。")

    def to_dict(self) -> dict:
        return {
            "feature_weights": dict(self.feature_weights),
            "temperature": self.temperature,
            "segment_weights": dict(self.segment_weights),
            "seed": self.seed,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ModelParams":
        return cls(
            feature_weights=dict(
                data.get("feature_weights", DEFAULT_FEATURE_WEIGHTS)
            ),
            temperature=data.get("temperature", 1.0),
            segment_weights=dict(
                data.get("segment_weights", DEFAULT_SEGMENT_WEIGHTS)
            ),
            seed=data.get("seed", 0),
        )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _place_rate(horse: dict) -> float | None:
    value = horse.get("place_rate_3")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("place_rate_3 は数値でなければなりません。")
    rate = float(value)
    if not 0.0 <= rate <= 1.0:
        raise ValueError("place_rate_3 は 0.0 から 1.0 の範囲でなければなりません。")
    return rate


def _rating(horse: dict, params: ModelParams, segment: str) -> float:
    features = horse.get("features") or {}
    if not isinstance(features, dict):
        raise ValueError("features は辞書でなければなりません。")
    total = 0.0
    for name, weight in params.feature_weights.items():
        value = features.get(name, 0.0)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"特徴量 {name} は数値でなければなりません。")
        total += weight * float(value)
    return total * params.segment_weights.get(segment, 1.0)


def _win_probabilities(ratings: list[float], temperature: float) -> list[float]:
    scaled = [rating / temperature for rating in ratings]
    top = max(scaled)
    weights = [math.exp(value - top) for value in scaled]
    total = sum(weights)
    return [weight / total for weight in weights]


def _validate_snapshot(snapshot: dict) -> str:
    if not isinstance(snapshot, dict):
        raise ValueError("スナップショットは辞書でなければなりません。")
    snapshot_id = snapshot.get("snapshot_id")
    if not isinstance(snapshot_id, str) or not snapshot_id:
        raise ValueError("snapshot_id が必要です。")
    if "lockbox" in snapshot_id.lower():
        raise ValueError("Lockbox は最終検証用のため、探索では使えません。")
    races = snapshot.get("races")
    if not isinstance(races, list) or not races:
        raise ValueError("races が必要です。")
    return snapshot_id


def load_snapshot(path: str | Path) -> dict:
    """スナップショット JSON を読む。Lockbox と data/races は拒否する。"""
    path = Path(path)
    lowered = [part.lower() for part in path.parts]
    if "lockbox" in path.name.lower() or "lockbox" in lowered:
        raise ValueError("Lockbox は最終検証用のため、探索では使えません。")
    if "data" in lowered and "races" in lowered:
        raise ValueError("data/races は ML の学習・評価データとして使えません。")
    with path.open(encoding="utf-8") as handle:
        snapshot = json.load(handle)
    _validate_snapshot(snapshot)
    return snapshot


def predict_race(
    race: dict,
    params: ModelParams | None = None,
    snapshot_id: str = "",
    generated_at: str | None = None,
) -> dict:
    """1レースを予測する。``finish_position`` は予測に使わない。"""
    params = ModelParams() if params is None else params
    if not isinstance(snapshot_id, str) or not snapshot_id:
        raise ValueError("snapshot_id が必要です。")
    if not isinstance(race, dict):
        raise ValueError("race は辞書でなければなりません。")
    race_id = race.get("race_id")
    if not isinstance(race_id, str) or not race_id:
        raise ValueError("race_id が必要です。")
    horses = race.get("horses")
    if not isinstance(horses, list) or not horses:
        raise ValueError("horses が必要です。")
    segment = race.get("segment") or ""
    if not isinstance(segment, str):
        raise ValueError("segment は文字列でなければなりません。")
    scored = []
    for horse in horses:
        if not isinstance(horse, dict):
            raise ValueError("horse は辞書でなければなりません。")
        horse_id = horse.get("horse_id")
        if not isinstance(horse_id, str) or not horse_id:
            raise ValueError("horse_id が必要です。")
        scored.append(
            {
                "horse_id": horse_id,
                "rating": _rating(horse, params, segment),
                "place_rate_3": _place_rate(horse),
            }
        )
    probabilities = _win_probabilities(
        [item["rating"] for item in scored], params.temperature
    )
    for item, probability in zip(scored, probabilities):
        item["win_probability"] = probability
    ordered = sorted(
        scored, key=lambda item: (-item["win_probability"], item["horse_id"])
    )
    marks: dict = {}
    for index, mark in enumerate(("◎", "○", "▲")):
        if index < len(ordered):
            ordered[index]["mark"] = mark
            marks[mark] = ordered[index]["horse_id"]
    for item in ordered:
        item.setdefault("mark", None)
    remaining = ordered[3:]
    with_rate = [item for item in remaining if item["place_rate_3"] is not None]
    star = None
    if with_rate:
        star = sorted(
            with_rate,
            key=lambda item: (
                -item["place_rate_3"],
                -item["win_probability"],
                item["horse_id"],
            ),
        )[0]
        star["mark"] = "★"
        marks["★"] = star["horse_id"]
    delta_candidates = sorted(
        [
            item
            for item in remaining
            if item is not star
            and item["place_rate_3"] is not None
            and item["place_rate_3"] >= DELTA_MIN_PLACE_RATE
        ],
        key=lambda item: (
            -item["place_rate_3"],
            -item["win_probability"],
            item["horse_id"],
        ),
    )[:2]
    for item in delta_candidates:
        item["mark"] = "△"
    marks["△"] = [item["horse_id"] for item in delta_candidates]
    predictions = [
        {
            "horse_id": item["horse_id"],
            "rating": item["rating"],
            "win_probability": item["win_probability"],
            "rank": rank,
            "mark": item["mark"],
            "place_rate_3": item["place_rate_3"],
        }
        for rank, item in enumerate(ordered, start=1)
    ]
    return {
        "model_version": MODEL_VERSION,
        "snapshot_id": snapshot_id,
        "race_id": race_id,
        "segment": segment or None,
        "generated_at": generated_at or _now_iso(),
        "seed": params.seed,
        "marks": marks,
        "predictions": predictions,
    }


def predict_snapshot(
    snapshot: dict,
    params: ModelParams | None = None,
    generated_at: str | None = None,
) -> list[dict]:
    snapshot_id = _validate_snapshot(snapshot)
    return [
        predict_race(
            race, params=params, snapshot_id=snapshot_id, generated_at=generated_at
        )
        for race in snapshot["races"]
    ]


def _synthetic_snapshot() -> dict:
    """自己テスト用の合成スナップショット。実データは使わない。"""
    return {
        "snapshot_id": "synthetic-exploration-001",
        "races": [
            {
                "race_id": "race-01",
                "segment": "turf",
                "horses": [
                    {
                        "horse_id": "horse-a",
                        "features": {
                            "speed_index": 1.0,
                            "recent_form": 0.9,
                            "class_level": 0.8,
                        },
                        "place_rate_3": 0.40,
                        "finish_position": 2,
                    },
                    {
                        "horse_id": "horse-b",
                        "features": {
                            "speed_index": 0.9,
                            "recent_form": 0.8,
                            "class_level": 0.7,
                        },
                        "place_rate_3": 0.35,
                        "finish_position": 1,
                    },
                    {
                        "horse_id": "horse-c",
                        "features": {
                            "speed_index": 0.7,
                            "recent_form": 0.6,
                            "class_level": 0.5,
                        },
                        "place_rate_3": 0.45,
                        "finish_position": 3,
                    },
                    {
                        "horse_id": "horse-d",
                        "features": {
                            "speed_index": 0.5,
                            "recent_form": 0.4,
                            "class_level": 0.3,
                        },
                        "place_rate_3": 0.30,
                        "finish_position": 4,
                    },
                    {
                        "horse_id": "horse-e",
                        "features": {
                            "speed_index": 0.3,
                            "recent_form": 0.2,
                            "class_level": 0.1,
                        },
                        "place_rate_3": 0.10,
                        "finish_position": 5,
                    },
                ],
            },
            {
                "race_id": "race-02",
                "segment": "dirt",
                "horses": [
                    {
                        "horse_id": "horse-f",
                        "features": {"speed_index": 0.8},
                        "place_rate_3": 0.25,
                        "finish_position": 1,
                    },
                    {
                        "horse_id": "horse-g",
                        "features": {"speed_index": 0.6},
                        "place_rate_3": 0.20,
                        "finish_position": 2,
                    },
                    {
                        "horse_id": "horse-h",
                        "features": {"speed_index": 0.4},
                        "place_rate_3": 0.15,
                        "finish_position": 3,
                    },
                ],
            },
        ],
    }


def selftest() -> None:
    snapshot = _synthetic_snapshot()
    generated_at = "2026-12-02T00:00:00Z"
    first = predict_snapshot(snapshot, generated_at=generated_at)
    second = predict_snapshot(snapshot, generated_at=generated_at)
    assert first == second, "同じ入力では同じ出力でなければならない"
    assert len(first) == 2
    assert first[0]["model_version"] == MODEL_VERSION
    assert first[0]["snapshot_id"] == "synthetic-exploration-001"
    assert first[0]["generated_at"] == generated_at
    total = sum(item["win_probability"] for item in first[0]["predictions"])
    assert abs(total - 1.0) < 1e-9, "勝率の合計は 1 でなければならない"
    marks = [item["mark"] for item in first[0]["predictions"]]
    assert marks == ["◎", "○", "▲", "★", None], f"印の並びが想定と違う: {marks}"
    assert first[0]["marks"]["★"] == "horse-d", "★は上位3頭以外で3着内率最大の馬"
    assert first[0]["marks"]["△"] == []
    assert "★" not in first[1]["marks"], "3頭立てでは★は付かない"
    try:
        ModelParams(temperature=0)
    except ValueError:
        pass
    else:
        raise AssertionError("temperature が 0 のときは拒否しなければならない")
    try:
        _validate_snapshot({"snapshot_id": "lockbox-final", "races": []})
    except ValueError:
        pass
    else:
        raise AssertionError("Lockbox の識別子は拒否しなければならない")
    try:
        predict_snapshot({"races": []})
    except ValueError:
        pass
    else:
        raise AssertionError("snapshot_id が無いときは拒否しなければならない")
    print("model_v1 自己テストOK（確率合計1・印の規則・決定性・Lockbox拒否）")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="決定的モデル v1 で予測する。")
    parser.add_argument("--selftest", action="store_true", help="自己テストを実行する。")
    parser.add_argument("--snapshot", help="スナップショット JSON のパス。")
    parser.add_argument("--output", help="予測 JSON の出力先。未指定なら標準出力。")
    args = parser.parse_args(argv)
    if args.selftest:
        selftest()
        return 0
    if not args.snapshot:
        parser.error("--snapshot か --selftest が必要です。")
    results = predict_snapshot(load_snapshot(args.snapshot))
    text = json.dumps(results, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
