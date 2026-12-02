"""馬単位の特徴量（第2世代の組み込み準備: SPEED・L3F・FIT・WT・PACE・BASIC）。

時点分離（厳守）:
- 各レースの特徴量は、同じ馬の「当該レースより前の日付」の出走成績だけから作る（同日のレースは含めない）。
- 当該レースの結果（finish_position・time_diff_sec・last_3f_sec・passage）は、そのレース自身の特徴量に使わない。
- 当該レース前に分かる値（斤量 weight_kg・馬体重増減 body_weight_diff・枠 draw・馬齢 age）は使ってよい。
- 市場情報（odds・popularity）は使わない。

欠損の扱い: 過去成績が無い（新馬など）場合は中立値 0.0 とし、欠損の件数を報告する（既定値使用の宣言は台帳に記載する）。
"""
from __future__ import annotations
from collections import defaultdict

FEATURES = ("SPEED", "L3F", "FIT", "WT", "PACE", "BASIC")


def _past_runs(history: dict, horse_id: str, before_date: str) -> list[dict]:
    return [run for run in history.get(horse_id, []) if run["race_date"] < before_date]


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def horse_features(horse: dict, race: dict, history: dict) -> dict:
    """1頭分の特徴量。history は horse_id -> 過去の出走リスト（当該レースより前のものだけを使う）。"""
    hid = str(horse["horse_id"])
    past = _past_runs(history, hid, race["race_date"])
    n = max(int(race.get("head_count") or len(race.get("horses", [])) or 1), 1)
    speed = _mean([-r["time_diff_sec"] for r in past if r.get("time_diff_sec") is not None])
    l3f = _mean([-r["last_3f_sec"] for r in past if r.get("last_3f_sec") is not None])
    dist = race.get("distance_m")
    fit_runs = [r for r in past if r.get("surface") == race.get("surface") and dist is not None
                and r.get("distance_m") is not None and abs(r["distance_m"] - dist) <= 200]
    fit = (len(fit_runs) / len(past)) if past else None
    pace = _mean([-(r["first_passage"] / r["head_count"]) for r in past
                  if r.get("first_passage") is not None and r.get("head_count")])
    wt = None
    if horse.get("body_weight_diff") is not None:
        wt = -abs(float(horse["body_weight_diff"])) / 10.0
    basic = None
    if horse.get("age") is not None and horse.get("draw") is not None:
        basic = {"age": float(horse["age"]) / 10.0, "draw": float(horse["draw"]) / n}
    values = {
        "SPEED": speed, "L3F": l3f, "FIT": fit, "WT": wt, "PACE": pace,
        "BASIC": None if basic is None else basic["age"] + basic["draw"],
    }
    return {k: (0.0 if v is None else float(v)) for k, v in values.items()}, \
        {k: (v is None) for k, v in values.items()}


def build(races: list[dict]) -> list[dict]:
    """レースを日付順に処理し、各馬の特徴量を作る。結果は、その後に履歴へ追加する（時点分離）。"""
    history: dict[str, list[dict]] = defaultdict(list)
    out = []
    for race in sorted(races, key=lambda r: (r["race_date"], r["race_id"])):
        horses_out = []
        for h in race["horses"]:
            feats, missing = horse_features(h, race, history)
            horses_out.append({"horse_id": str(h["horse_id"]), "features": feats,
                               "missing": missing, "finish_position": h.get("finish_position")})
        out.append({"race_id": race["race_id"], "race_date": race["race_date"],
                    "surface": race.get("surface"), "horses": horses_out})
        # 結果を履歴へ（以降のレースのため）
        n = len(race["horses"])
        for h in race["horses"]:
            history[str(h["horse_id"])].append({
                "race_date": race["race_date"], "surface": race.get("surface"),
                "distance_m": race.get("distance_m"), "head_count": n,
                "time_diff_sec": h.get("time_diff_sec"), "last_3f_sec": h.get("last_3f_sec"),
                "first_passage": _first_passage(h.get("passage"))})
    return out


def _first_passage(passage) -> int | None:
    if not passage:
        return None
    try:
        return int(str(passage).split("-")[0])
    except ValueError:
        return None


def selftest() -> None:
    def race(rid, date, horses, surface="dirt", dist=1200):
        return {"race_id": rid, "race_date": date, "surface": surface, "distance_m": dist,
                "head_count": len(horses), "horses": horses}
    def hz(hid, finish, td, l3f, passage="1-1", age=3, draw=1, bw=0):
        return {"horse_id": hid, "finish_position": finish, "time_diff_sec": td, "last_3f_sec": l3f,
                "passage": passage, "age": age, "draw": draw, "body_weight_diff": bw}
    races = [
        race("r1", "2023-01-01", [hz("A", 1, 0.0, 34.0), hz("B", 2, 0.5, 35.0)]),
        race("r2", "2023-01-08", [hz("A", 2, 0.3, 34.5, "3-3"), hz("B", 1, 0.0, 34.0, "2-2")], surface="turf"),
        race("r3", "2023-01-15", [hz("A", 1, 0.0, 33.5, bw=-8), hz("B", 3, 0.8, 35.5, bw=4)]),
    ]
    feats = {(x["race_id"], h["horse_id"]): h for x in build(races) for h in x["horses"]}
    # 初出走（r1）は過去が無い: 中立値 0 と欠損フラグ
    assert feats[("r1", "A")]["features"]["SPEED"] == 0.0 and feats[("r1", "A")]["missing"]["SPEED"]
    # r3 の A の SPEED は r1・r2 の2走の平均（−time_diff）: (−0.0 + −0.3)/2 = −0.15
    assert abs(feats[("r3", "A")]["features"]["SPEED"] - (-0.15)) < 1e-12
    # FIT（dirt 1200 の一致）: r1 は一致、r2 は芝で不一致 → 1/2
    assert abs(feats[("r3", "A")]["features"]["FIT"] - 0.5) < 1e-12
    # 同日のレースは含めない: 同じ日付の別レースの結果は、その日の特徴量に入らない
    same_day = build([race("s1", "2023-02-01", [hz("A", 1, 0.0, 30.0)]),
                      race("s2", "2023-02-01", [hz("A", 9, 9.0, 99.0)])])
    assert all(h["features"]["SPEED"] == 0.0 for x in same_day for h in x["horses"]), "同日の結果が混入"
    # 体重増減 WT（当該レース前の値を使う）
    assert abs(feats[("r3", "A")]["features"]["WT"] - (-0.8)) < 1e-12
    print("horse_features.py 自己テストOK")


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        selftest()
    else:
        print(__doc__)
