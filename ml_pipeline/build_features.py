#!/usr/bin/env python3
"""build-features: 発走前に確定していた情報のみを使う特徴量生成。

設計方針(ユーザー依頼セクション3「データリークの完全防止」「ターゲット設計」):
- 特徴量は対象レースの日付より**厳密に前**のレコードのみから計算する。
  違反はassert_no_leak()で例外を出して止める(数値を出さない、CLAUDE.mdの
  「異常なら止める」方針と同じ)。
- 欠損は0や平均値で埋めず、Noneのまま返し missing_reasons に理由を記録する
  (methodology/collection_spec.mdの「未取得（理由）」表記ルールと同じ思想。
  AIが勝手に代用値を作ると、そのレコードが「本当に0点だった」のか
  「取得できなかった」のか区別できなくなるため)。
- target_mod はタイム差0.0秒の同着を1着と同様に扱う(ユーザー依頼セクション3)。

入力データモデル(1行=1頭の1走。実データ化は fetch_historical_results.py の担当):
    {
        "race_id": str, "race_date": "YYYY-MM-DD", "horse_id": str,
        "umaban": int, "age": int, "sex": str, "weight_kg": float(斤量),
        "body_weight": float|None, "body_weight_diff": float|None,
        "jockey_id": str, "trainer_id": str, "draw": int,
        "distance_m": int, "surface": "turf"|"dirt", "track_condition": str,
        "course_id": str,  # 競馬場+芝ダ+距離のキー(騎手・調教師の条件別成績集計に使う)
        "popularity": int, "odds": float,
        "finish_position": int|None, "time_diff_sec": float|None,
    }

⚠️ 「直近賞金（芝・ダート別）」について(2026-11-29、持ち主依頼への対応時に明記):
本賞金データはrace.netkeiba.com/race/result.html(レース結果の一括取得)には
含まれておらず、db.netkeiba.com/horse/result/{horse_id}/ 等の馬ごとの個別ページを
別途取得する必要がある。数万件規模のバックフィルで馬ごとに追加リクエストを
発行するのはnetkeibaへの負荷・取得時間の観点で非現実的なため、本バージョンでは
「芝/ダート別の直近着順成績」(surface_recent_form)を代替指標として採用する
(賞金そのものではなく着順ベースの近似。将来、賞金データ取得が必要と判断されれば
別タスクとして追加する)。
"""
from __future__ import annotations

from time_series_split import parse_date


def target(row: dict) -> int:
    """1着フラグ。"""
    return 1 if row.get("finish_position") == 1 else 0


def target_mod(row: dict) -> int:
    """同着考慮版ターゲット: タイム差0.0秒(同着)も1着と同様に扱う
    (ユーザー依頼セクション3「タイム差0.0秒の同着考慮」)。
    finish_positionが1でなくても、1着との時間差が0.0秒なら同着1着とみなす。
    """
    if row.get("finish_position") == 1:
        return 1
    if row.get("time_diff_sec") == 0.0:
        return 1
    return 0


def assert_no_leak(history_rows: list[dict], as_of_date: str, date_key: str = "race_date") -> None:
    """特徴量生成に使う履歴行が、すべて対象日付より前であることを強制する監査。
    違反があれば即座にAssertionErrorで止める(ユーザー依頼「監査ログを強制する」に対応)。
    """
    as_of = parse_date(as_of_date)
    for r in history_rows:
        d = parse_date(r[date_key])
        assert d < as_of, (
            f"リーク検出: race_id={r.get('race_id')} の日付({d})が"
            f"対象レース日付({as_of})以降になっている(未来の情報を特徴量に混入させている)"
        )


def _past_rows(all_rows: list[dict], key: str, key_value, as_of_date: str,
                date_key: str = "race_date") -> list[dict]:
    """all_rowsのうちkeyがkey_valueに一致し、date_keyがas_of_dateより前の行だけを
    日付昇順で返す(フィルタそのものがリーク防止の実体)。
    """
    as_of = parse_date(as_of_date)
    rows = [r for r in all_rows if r.get(key) == key_value and parse_date(r[date_key]) < as_of]
    return sorted(rows, key=lambda r: parse_date(r[date_key]))


def horse_form_features(all_rows: list[dict], horse_id: str, as_of_date: str) -> tuple[dict, dict]:
    """1頭の過去成績から特徴量を作る。戻り値は (features, missing_reasons)。
    missing_reasonsに載った項目は欠損であり、features側はNoneになる
    (0や平均で埋めない。methodology/collection_spec.mdの欠損表記ルールと同じ思想)。
    """
    past = _past_rows(all_rows, "horse_id", horse_id, as_of_date)
    assert_no_leak(past, as_of_date)  # 生成に使う直前にも二重チェック(多重防御)

    features: dict = {}
    missing: dict = {}

    features["n_past_races"] = len(past)
    if not past:
        no_history_cols = [
            "avg_finish_last3", "last_finish_position", "last_time_diff_sec",
            "days_since_last_race", "body_weight_diff_last", "win_rate_lifetime",
            "turf_recent_avg_finish", "dirt_recent_avg_finish",
        ]
        for col in no_history_cols:
            features[col] = None
            missing[col] = "該当なし（過去走が無い新馬等）"
        return features, missing

    last3 = past[-3:]
    finishes = [r["finish_position"] for r in last3 if r.get("finish_position") is not None]
    features["avg_finish_last3"] = (sum(finishes) / len(finishes)) if finishes else None
    if not finishes:
        missing["avg_finish_last3"] = "未取得（ソースに存在しない）"

    # 前走着順・前走タイム差(直近走単独の情報。avg_finish_last3は直近3走の平均なので別軸)
    last_row = past[-1]
    features["last_finish_position"] = last_row.get("finish_position")
    if features["last_finish_position"] is None:
        missing["last_finish_position"] = "未取得（ソースに存在しない）"
    features["last_time_diff_sec"] = last_row.get("time_diff_sec")
    if features["last_time_diff_sec"] is None:
        missing["last_time_diff_sec"] = "未取得（ソースに存在しない）"

    last_race_date = parse_date(past[-1]["race_date"])
    features["days_since_last_race"] = (parse_date(as_of_date) - last_race_date).days

    last_bw_diff = past[-1].get("body_weight_diff")
    features["body_weight_diff_last"] = last_bw_diff
    if last_bw_diff is None:
        missing["body_weight_diff_last"] = "未取得（未発表）"

    wins = sum(target_mod(r) for r in past)
    features["win_rate_lifetime"] = wins / len(past)

    # 芝/ダート別の直近成績(「直近賞金」の代替指標、本ファイル冒頭のdocstring参照)
    for surface, label in (("turf", "turf_recent_avg_finish"), ("dirt", "dirt_recent_avg_finish")):
        same_surface = [r for r in past if r.get("surface") == surface]
        recent = same_surface[-5:]
        recent_finishes = [r["finish_position"] for r in recent if r.get("finish_position") is not None]
        if recent_finishes:
            features[label] = sum(recent_finishes) / len(recent_finishes)
        else:
            features[label] = None
            missing[label] = "該当なし（当該馬場（芝/ダート）での過去走が無い）"

    return features, missing


def _conditional_win_rate(all_rows: list[dict], filters: dict, as_of_date: str,
                           min_rides: int = 5) -> tuple[float | None, int]:
    """filtersの全条件に一致し、かつas_of_dateより前の行だけを対象にtarget_modの
    勝率を計算する(騎手・調教師の条件別成績の共通ロジック)。サンプル不足ならNoneを返す
    (data/backtest/kikuka_ev_lesson.mdの教訓=小サンプル統計のウィナーズカース対策)。
    """
    as_of = parse_date(as_of_date)
    past = [r for r in all_rows
            if all(r.get(k) == v for k, v in filters.items()) and parse_date(r["race_date"]) < as_of]
    n = len(past)
    if n < min_rides:
        return None, n
    return sum(target_mod(r) for r in past) / n, n


def jockey_course_stats(all_rows: list[dict], jockey_id: str, course_id: str,
                         as_of_date: str, min_rides: int = 5) -> tuple[dict, dict]:
    """騎手の「当該競馬場・距離・馬場状態」条件別成績(collection_spec.md必須項目)。"""
    win_rate, n = _conditional_win_rate(
        all_rows, {"jockey_id": jockey_id, "course_id": course_id}, as_of_date, min_rides
    )
    if win_rate is None:
        return (
            {"jockey_course_win_rate": None, "jockey_course_n": n},
            {"jockey_course_win_rate": f"未取得（サンプル不足: {n}件 < {min_rides}件）"},
        )
    return {"jockey_course_win_rate": win_rate, "jockey_course_n": n}, {}


def trainer_course_stats(all_rows: list[dict], trainer_id: str, course_id: str,
                          as_of_date: str, min_rides: int = 5) -> tuple[dict, dict]:
    """調教師の「当該競馬場・距離・馬場状態」条件別成績(騎手版と対称、collection_spec.md必須項目)。"""
    win_rate, n = _conditional_win_rate(
        all_rows, {"trainer_id": trainer_id, "course_id": course_id}, as_of_date, min_rides
    )
    if win_rate is None:
        return (
            {"trainer_course_win_rate": None, "trainer_course_n": n},
            {"trainer_course_win_rate": f"未取得（サンプル不足: {n}件 < {min_rides}件）"},
        )
    return {"trainer_course_win_rate": win_rate, "trainer_course_n": n}, {}


def build_feature_matrix(all_rows: list[dict], min_jockey_rides: int = 5) -> list[dict]:
    """全走データから、1走=1行の特徴量行列を作る。
    各行は as_of_date = その走のrace_date として、厳密にそれより前のデータのみを使う。
    """
    out = []
    for row in all_rows:
        as_of = row["race_date"]
        form_feats, form_missing = horse_form_features(all_rows, row["horse_id"], as_of)
        jockey_feats, jockey_missing = jockey_course_stats(
            all_rows, row["jockey_id"], row.get("course_id", ""), as_of, min_jockey_rides
        )
        trainer_feats, trainer_missing = trainer_course_stats(
            all_rows, row["trainer_id"], row.get("course_id", ""), as_of, min_jockey_rides
        )
        out.append({
            "race_id": row["race_id"],
            "race_date": row["race_date"],
            "horse_id": row["horse_id"],
            "umaban": row.get("umaban"),
            "odds": row.get("odds"),
            "popularity": row.get("popularity"),
            "draw": row.get("draw"),
            **form_feats,
            **jockey_feats,
            **trainer_feats,
            "missing_reasons": {**form_missing, **jockey_missing, **trainer_missing},
            "target": target(row),
            "target_mod": target_mod(row),
        })
    return out


if __name__ == "__main__":
    # 自己テスト用の合成データ(実データはfetch_historical_results.pyの担当)。
    # 馬Aは3走、馬Bは0走(新馬)という前提で、リーク無し・欠損明示を確認する。
    rows = [
        {"race_id": "r1", "race_date": "2023-01-01", "horse_id": "A", "umaban": 1,
         "jockey_id": "j1", "trainer_id": "t1", "draw": 1, "odds": 3.0, "popularity": 1,
         "course_id": "tokyo_turf_1600", "surface": "turf", "finish_position": 3, "time_diff_sec": 0.5,
         "body_weight_diff": 2},
        {"race_id": "r2", "race_date": "2023-02-01", "horse_id": "A", "umaban": 2,
         "jockey_id": "j1", "trainer_id": "t1", "draw": 2, "odds": 2.5, "popularity": 1,
         "course_id": "tokyo_turf_1600", "surface": "turf", "finish_position": 1, "time_diff_sec": -0.3,
         "body_weight_diff": -4},
        {"race_id": "r3", "race_date": "2023-03-01", "horse_id": "A", "umaban": 3,
         "jockey_id": "j1", "trainer_id": "t1", "draw": 3, "odds": 4.0, "popularity": 2,
         "course_id": "tokyo_dirt_1600", "surface": "dirt", "finish_position": 2, "time_diff_sec": 0.0,
         "body_weight_diff": 0},
        # 対象走: 馬Aの4走目。r1-r3のみを使って特徴量が作られるべき(r3自身とその後は含めない)
        {"race_id": "r4", "race_date": "2023-04-01", "horse_id": "A", "umaban": 4,
         "jockey_id": "j1", "trainer_id": "t1", "draw": 4, "odds": 2.0, "popularity": 1,
         "course_id": "tokyo_turf_1600", "surface": "turf", "finish_position": 1, "time_diff_sec": -0.5,
         "body_weight_diff": 1},
        # 馬B: 新馬(過去走無し)
        {"race_id": "r4", "race_date": "2023-04-01", "horse_id": "B", "umaban": 5,
         "jockey_id": "j2", "trainer_id": "t2", "draw": 5, "odds": 50.0, "popularity": 8,
         "course_id": "tokyo_turf_1600", "surface": "turf", "finish_position": 8, "time_diff_sec": 1.2,
         "body_weight_diff": None},
    ]

    feats_a, missing_a = horse_form_features(rows, "A", "2023-04-01")
    assert feats_a["n_past_races"] == 3, f"馬Aの対象走時点での過去走数は3のはず: {feats_a}"
    assert feats_a["avg_finish_last3"] == (3 + 1 + 2) / 3
    assert feats_a["days_since_last_race"] == 31, "2023-03-01から2023-04-01は31日"
    # r3は同着(time_diff_sec=0.0)なのでtarget_modでは勝ちとして数えるはず -> 3走中2勝
    assert feats_a["win_rate_lifetime"] == 2 / 3, f"同着を勝ちに数えるとwin_rateは2/3のはず: {feats_a}"
    # 前走(r3、ダート)の着順・タイム差がそのまま入るはず
    assert feats_a["last_finish_position"] == 2 and feats_a["last_time_diff_sec"] == 0.0, feats_a
    # 芝(r1,r2: 着3,着1 → 平均2.0)/ダート(r3: 着2 → 平均2.0)別の直近成績
    assert feats_a["turf_recent_avg_finish"] == 2.0, feats_a
    assert feats_a["dirt_recent_avg_finish"] == 2.0, feats_a
    assert missing_a == {}, "馬Aは過去走が十分あり欠損は無いはず"
    print(f"馬Aの特徴量(2023-04-01時点、r4=対象走自身は使わない): {feats_a}")

    feats_b, missing_b = horse_form_features(rows, "B", "2023-04-01")
    assert feats_b["n_past_races"] == 0
    assert feats_b["avg_finish_last3"] is None and "avg_finish_last3" in missing_b, (
        "新馬は欠損としてNone+理由付きで返すべき(0で埋めてはいけない)"
    )
    print(f"馬Bの特徴量(新馬、欠損明示): {feats_b} / missing={missing_b}")

    # リーク検知: 対象走自身(r4, 2023-04-01)を誤って履歴に含めてしまった場合に例外が出るか
    try:
        assert_no_leak(rows, as_of_date="2023-04-01")
        raise RuntimeError("リークを検知できていない(自己テスト失敗): r4自身が履歴に混入している")
    except AssertionError:
        print("assert_no_leak: 対象走自身の日付混入(リーク)を正しく検知")

    # 騎手条件別成績: サンプル不足(5件未満)ならNone+理由を返すはず
    jfeats, jmissing = jockey_course_stats(rows, "j1", "tokyo_turf_1600", "2023-04-01", min_rides=5)
    assert jfeats["jockey_course_win_rate"] is None and "jockey_course_win_rate" in jmissing, (
        f"騎手j1は3件しか無く最小サンプル5件未満のため欠損のはず: {jfeats}"
    )
    print(f"jockey_course_stats(サンプル不足): {jfeats} / {jmissing}")

    jfeats2, jmissing2 = jockey_course_stats(rows, "j1", "tokyo_turf_1600", "2023-04-01", min_rides=2)
    # tokyo_turf_1600でのj1はr1(着3)・r2(着1)の2戦(r3はtokyo_dirt_1600で別コース扱い)なので1/2勝
    assert jfeats2["jockey_course_win_rate"] == 1 / 2 and jmissing2 == {}, jfeats2
    print(f"jockey_course_stats(最小サンプル2件に緩和): {jfeats2}")

    # trainer_course_stats: 騎手版と対称のロジック(t1はtokyo_turf_1600でr1,r2の2戦1勝)
    tfeats, tmissing = trainer_course_stats(rows, "t1", "tokyo_turf_1600", "2023-04-01", min_rides=2)
    assert tfeats["trainer_course_win_rate"] == 1 / 2 and tmissing == {}, tfeats
    print(f"trainer_course_stats: {tfeats}")

    # build_feature_matrix 全体の自己テスト: 対象走自身の情報が特徴量に混ざっていないか
    matrix = build_feature_matrix(rows, min_jockey_rides=2)
    row_a4 = next(m for m in matrix if m["race_id"] == "r4" and m["horse_id"] == "A")
    assert row_a4["n_past_races"] == 3, "対象走(r4)自身を過去走数に数えてはいけない"
    assert row_a4["target"] == 1 and row_a4["target_mod"] == 1, "r4は単独1着なのでtarget=target_mod=1"
    row_b4 = next(m for m in matrix if m["race_id"] == "r4" and m["horse_id"] == "B")
    assert row_b4["target"] == 0 and row_b4["missing_reasons"]["avg_finish_last3"]
    print(f"build_feature_matrix: {len(matrix)}行生成、対象走自身の混入無しを確認")

    print("build_features.py 自己テストすべてOK")
