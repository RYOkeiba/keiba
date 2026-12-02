"""class_level（クラス水準）の修正版（AF-EVO-FEAT-CLASS-01）。

現行 build_snapshot.py は grade（重賞格付け）だけから class_level を作るため、充足率が約4%で、
ほぼ全レースが既定値 0.3 になり変異の効果が出ない（欠陥）。
本モジュールは Release の class_level（未勝利・新馬・オープン等。充足率 約53.6%）と、
grade（G1/G2/G3、JG1/JG2/JG3）を使い、欠損は既定値ではなく「欠損フラグ」として分けて返す。

方針:
- 重賞は grade から（G1 1.0 / G2 0.8 / G3 0.6。JG は同じ値）。
- 重賞でなければ class_level の値から（新馬 0.2 / 未勝利 0.3 / オープン 0.7）。未知の値は欠損扱い。
- どちらも無い場合は value=None・missing=True（既定値を黙って入れない）。
- 市場情報（odds・popularity）は使わない（リークなし・時点は当該レース自身の情報のみ）。
"""
from __future__ import annotations

GRADE_VALUE = {"G1": 1.0, "G2": 0.8, "G3": 0.6, "JG1": 1.0, "JG2": 0.8, "JG3": 0.6}
CLASS_VALUE = {"新馬": 0.2, "未勝利": 0.3, "オープン": 0.7}


def class_level_of(race: dict) -> dict:
    """1レースから class_level と由来・欠損フラグを返す。"""
    grade = race.get("grade")
    if grade in GRADE_VALUE:
        return {"value": GRADE_VALUE[grade], "source": "grade", "missing": False}
    cls = race.get("class_level")
    if cls in CLASS_VALUE:
        return {"value": CLASS_VALUE[cls], "source": "class_level", "missing": False}
    return {"value": None, "source": "none", "missing": True}


DEFAULT_FILL = 0.3  # 方針B（参謀判断・本線）: 欠損は中立値 0.3 で埋める（既定値使用の宣言は台帳の仮説定義に明記）


def class_level_policy_b(race: dict) -> dict:
    """方針B（本線）: 欠損は DEFAULT_FILL で埋め、欠損フラグを独立した特徴として返す。
    全 9,367 レースで評価する第2世代の比較（市場ベースライン 1.9012 と同一集合）に使う。"""
    info = class_level_of(race)
    if info["missing"]:
        return {"class_level": DEFAULT_FILL, "class_level_missing": 1.0}
    return {"class_level": info["value"], "class_level_missing": 0.0}


def coverage(races: list[dict]) -> dict:
    """充足率の内訳（スナップショット作成前の検査用）。"""
    n = len(races)
    counts = {"grade": 0, "class_level": 0, "none": 0}
    for r in races:
        counts[class_level_of(r)["source"]] += 1
    filled = counts["grade"] + counts["class_level"]
    return {"n_races": n, "counts": counts,
            "fill_rate": (filled / n) if n else 0.0}


def selftest() -> None:
    assert class_level_of({"grade": "G1", "class_level": "新馬"}) == {"value": 1.0, "source": "grade", "missing": False}, "重賞は grade 優先"
    assert class_level_of({"grade": None, "class_level": "未勝利"})["value"] == 0.3
    assert class_level_of({"grade": "JG2", "class_level": None})["value"] == 0.8
    miss = class_level_of({"grade": None, "class_level": None})
    assert miss["missing"] is True and miss["value"] is None, "欠損は既定値を入れず欠損扱い"
    assert class_level_of({"grade": None, "class_level": "不明な値"})["missing"] is True, "未知の値は欠損扱い"
    cov = coverage([{"grade": "G3"}, {"class_level": "新馬"}, {}, {"grade": None, "class_level": None}])
    assert cov["counts"] == {"grade": 1, "class_level": 1, "none": 2} and abs(cov["fill_rate"] - 0.5) < 1e-12
    b = class_level_policy_b({"grade": None, "class_level": None})
    assert b == {"class_level": 0.3, "class_level_missing": 1.0}, "方針B: 欠損は0.3＋欠損フラグ"
    b = class_level_policy_b({"grade": "G2", "class_level": None})
    assert b == {"class_level": 0.8, "class_level_missing": 0.0}, "方針B: 充足時はフラグ0"
    print("class_level.py 自己テストOK")


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        selftest()
    else:
        print(__doc__)
