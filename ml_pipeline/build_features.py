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
- target_mod はタイム差0.0秒の同着を1着と同様に扱う(ユーザー依頼セクション3)。ただしハナ・アタマ差の2着も1扱いになるため、
  学習/評価ラベルと履歴の勝率特徴量は既定で真の1着(target)を使う(PDCA#12〜#13、HISTORY_WIN_LABEL参照)。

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

⚠️ 性能・正確性上の注意(2026-11-29、4.6万行の実データ投入時に発覚・修正):
1. build_feature_matrix()は元々「対象行の集合」をそのまま履歴探索プールとしても使っていた。
   これではValid/Testの特徴量を作る際にTrain期間の過去走が見えず、実際には2走目以降の馬が
   「新馬」と誤判定される(=特徴量が不当にスパースになる)バグがあった。
   target_rows(特徴量を作る対象)とhistory_pool(履歴探索に使えるプール、通常は
   Train+Valid+Testの全期間)を分離し、日付フィルタ(as_of_date未満のみ)でリークは防ぎつつ、
   対象期間より前の全履歴を正しく使えるようにした。
2. 素朴な実装は対象行ごとにhistory_poolを毎回線形走査するためO(n×m)になり、
   数万行規模では実用的な時間で終わらない。馬ID別・(騎手,コース)別・(調教師,コース)別に
   日付ソート済みインデックスを1回だけ構築し、各行の処理をbisect(二分探索)でO(log n)に
   した(全体でO((n+m) log m)程度)。
"""
from __future__ import annotations

import bisect

from time_series_split import parse_date

# ── PDCA#3特徴量拡張(2026-11-29、持ち主依頼): クラス昇降級・距離/馬場変更・乗替り・
# 脚質・コース補正タイム指標 ──────────────────────────────────────────
# クラス(条件戦)の序列。JRAの一般的な条件クラス名称(新馬<未勝利<1勝<2勝<3勝<オープン)。
# 旧称(500万下等)は現行の勝利数クラスと同格として同じ順位に揃える。
CLASS_ORDER = {
    "新馬": 0, "未勝利": 0,
    "1勝クラス": 1, "500万下": 1,
    "2勝クラス": 2, "1000万下": 2,
    "3勝クラス": 3, "1600万下": 3,
    "オープン": 4,
}
GRADE_ORDER = {"G3": 5, "G2": 6, "G1": 7}  # 重賞はオープン(4)より上位
MIN_COURSE_BASELINE_N = 20  # コース基準値(補正タイム指標)に必要な最小サンプル数


def class_rank(row: dict) -> int | None:
    """レースのクラス序列を1つの数値にする(重賞はgrade、条件戦はclass_levelを見る)。
    両方不明なら欠損(None)として扱う(0で埋めない)。
    """
    grade = row.get("grade")
    if grade in GRADE_ORDER:
        return GRADE_ORDER[grade]
    class_level = row.get("class_level")
    if class_level in CLASS_ORDER:
        return CLASS_ORDER[class_level]
    return None


def running_style_from_passage(passage: str | None, head_count: int | None) -> int | None:
    """通過順(例: "15-14-8-4")の最初のコーナー位置と出走頭数から、脚質を
    0(逃げ・先行)〜3(追い込み)の順序尺度に簡略化する。
    本来の脚質判定は複数コーナー・レース展開を見るより精緻な分析だが、
    ここでは「最初のコーナーでの相対位置」という透明で再現可能な近似指標とする
    (厳密な脚質分類ではなく代理指標である旨を明記)。
    """
    if not passage or not head_count or head_count <= 1:
        return None
    first_leg = passage.split("-")[0].strip()
    if not first_leg.isdigit():
        return None
    rel = int(first_leg) / head_count
    if rel <= 0.25:
        return 0  # 逃げ・先行
    if rel <= 0.5:
        return 1  # 先行〜差し
    if rel <= 0.75:
        return 2  # 差し
    return 3  # 追い込み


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


# 履歴特徴量(過去勝率系)の「勝ち」定義(PDCA#13、2026-11-30): 既定は真の1着(`target`、finish_position==1)。
# 旧定義`target_mod`はタイム差0.0秒のハナ・アタマ差の2着も勝ちに数える(PDCA#11発見)ため、既定を"target"へ変更。
# 旧結果の再現にだけ"target_mod"へ切り替える(run_pdca4.pyの--hist-label mod)。呼び出し時に参照する。
HISTORY_WIN_LABEL = "target"


def history_win(row: dict) -> int:
    """履歴行(過去走)の勝ちフラグ。HISTORY_WIN_LABELで真の1着/旧定義を切り替える。"""
    return target_mod(row) if HISTORY_WIN_LABEL == "target_mod" else target(row)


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
    日付昇順で返す(フィルタそのものがリーク防止の実体)。小規模・単発呼び出し向け
    (O(n)線形走査。大量データをまとめて処理する場合は build_feature_matrix の
    インデックス方式を使うこと)。
    """
    as_of = parse_date(as_of_date)
    rows = [r for r in all_rows if r.get(key) == key_value and parse_date(r[date_key]) < as_of]
    return sorted(rows, key=lambda r: parse_date(r[date_key]))


_NO_HISTORY_COLS = [
    "avg_finish_last3", "last_finish_position", "last_time_diff_sec",
    "days_since_last_race", "body_weight_diff_last", "win_rate_lifetime",
    "same_surface_recent_avg_finish",
    "class_rank_change", "distance_change", "surface_change", "jockey_switch",
    "weight_kg_change", "is_layoff_return", "last_running_style",
]


def _horse_form_from_past(past: list[dict], as_of_date: str, today_row: dict | None = None) -> tuple[dict, dict]:
    """既に「対象馬・日付昇順・as_of_date未満」でフィルタ済みのpastから特徴量を作る
    (実際の計算ロジック本体。horse_form_features()とbuild_feature_matrix()の
    高速パスの両方からここを呼ぶ、単一のソースオブトゥルース)。

    today_row: 対象走(今日のレース)自身の行(surface/distance_m/class_level/grade/
    jockey_id/weight_kg等)。前走との比較が必要な特徴量(クラス昇降級・距離延長短縮・
    馬場替わり・騎手乗替り・斤量増減)、および「今日の馬場と同じ条件での直近成績」
    (same_surface_recent_avg_finish、2026-11-29本格PDCA#1で発覚した共線性の修正
    ——以前はturf_recent_avg_finish/dirt_recent_avg_finishの2列に分けていたが、
    1頭につき通常どちらか一方しか値を持たず強く相互排他的に相関していたため、
    1列に統合した)に使う。Noneの場合はこれらを欠損として扱う。
    """
    features: dict = {}
    missing: dict = {}

    features["n_past_races"] = len(past)
    if not past:
        for col in _NO_HISTORY_COLS:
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

    last_race_date = parse_date(last_row["race_date"])
    features["days_since_last_race"] = (parse_date(as_of_date) - last_race_date).days

    last_bw_diff = last_row.get("body_weight_diff")
    features["body_weight_diff_last"] = last_bw_diff
    if last_bw_diff is None:
        missing["body_weight_diff_last"] = "未取得（未発表）"

    wins = sum(history_win(r) for r in past)
    features["win_rate_lifetime"] = wins / len(past)

    surface = today_row.get("surface") if today_row else None

    # 今日と同じ馬場(芝/ダート)での直近成績(「直近賞金」の代替指標、本ファイル冒頭のdocstring参照。
    # surfaceが分からない場合(today_rowが無い等)は欠損として扱う)
    if surface is None:
        features["same_surface_recent_avg_finish"] = None
        missing["same_surface_recent_avg_finish"] = "未取得（対象走の馬場種別が不明）"
    else:
        same_surface = [r for r in past if r.get("surface") == surface]
        recent = same_surface[-5:]
        recent_finishes = [r["finish_position"] for r in recent if r.get("finish_position") is not None]
        if recent_finishes:
            features["same_surface_recent_avg_finish"] = sum(recent_finishes) / len(recent_finishes)
        else:
            features["same_surface_recent_avg_finish"] = None
            missing["same_surface_recent_avg_finish"] = "該当なし（当該馬場での過去走が無い）"

    # ── PDCA#3: 前走との比較に基づく特徴量(today_rowが無ければ欠損) ──
    if today_row is None:
        for col in ("class_rank_change", "distance_change", "surface_change",
                    "jockey_switch", "weight_kg_change"):
            features[col] = None
            missing[col] = "未取得（対象走の情報が不明）"
    else:
        today_class_rank = class_rank(today_row)
        last_class_rank = class_rank(last_row)
        if today_class_rank is not None and last_class_rank is not None:
            features["class_rank_change"] = today_class_rank - last_class_rank
        else:
            features["class_rank_change"] = None
            missing["class_rank_change"] = "未取得（クラス情報が不明）"

        today_distance = today_row.get("distance_m")
        last_distance = last_row.get("distance_m")
        if today_distance is not None and last_distance is not None:
            features["distance_change"] = today_distance - last_distance
        else:
            features["distance_change"] = None
            missing["distance_change"] = "未取得（距離情報が不明）"

        last_surface = last_row.get("surface")
        if surface is not None and last_surface is not None:
            features["surface_change"] = 1 if surface != last_surface else 0
        else:
            features["surface_change"] = None
            missing["surface_change"] = "未取得（馬場情報が不明）"

        today_jockey = today_row.get("jockey_id")
        last_jockey = last_row.get("jockey_id")
        if today_jockey and last_jockey:
            features["jockey_switch"] = 1 if today_jockey != last_jockey else 0
        else:
            features["jockey_switch"] = None
            missing["jockey_switch"] = "未取得（騎手情報が不明）"

        today_weight_kg = today_row.get("weight_kg")
        last_weight_kg = last_row.get("weight_kg")
        if today_weight_kg is not None and last_weight_kg is not None:
            features["weight_kg_change"] = today_weight_kg - last_weight_kg
        else:
            features["weight_kg_change"] = None
            missing["weight_kg_change"] = "未取得（斤量情報が不明）"

    # 休養明けフラグ(90日以上の間隔、線形モデルでも閾値効果を捉えやすくする)
    features["is_layoff_return"] = 1 if features["days_since_last_race"] >= 90 else 0

    # 前走の脚質(通過順ベースの簡略指標、本ファイル冒頭のrunning_style_from_passage参照)
    features["last_running_style"] = running_style_from_passage(
        last_row.get("passage"), last_row.get("head_count")
    )
    if features["last_running_style"] is None:
        missing["last_running_style"] = "未取得（通過順または出走頭数が不明）"

    return features, missing


def horse_form_features(all_rows: list[dict], horse_id: str, as_of_date: str,
                         today_row: dict | None = None) -> tuple[dict, dict]:
    """1頭の過去成績から特徴量を作る(小規模・単発呼び出し向け、O(n)線形走査)。
    戻り値は (features, missing_reasons)。
    """
    past = _past_rows(all_rows, "horse_id", horse_id, as_of_date)
    assert_no_leak(past, as_of_date)  # 生成に使う直前にも二重チェック(多重防御)
    return _horse_form_from_past(past, as_of_date, today_row)


def _win_rate_from_past(past: list[dict], min_rides: int) -> tuple[float | None, int]:
    """既にフィルタ済みのpastから勝率(勝ち定義はhistory_win、既定=真の1着)を計算する(計算ロジック本体)。
    サンプル不足ならNoneを返す(data/backtest/kikuka_ev_lesson.mdの教訓=
    小サンプル統計のウィナーズカース対策)。
    """
    n = len(past)
    if n < min_rides:
        return None, n
    return sum(history_win(r) for r in past) / n, n


def _win_rate_feature_dict(past: list[dict], min_rides: int, feature_prefix: str) -> tuple[dict, dict]:
    win_rate, n = _win_rate_from_past(past, min_rides)
    if win_rate is None:
        return (
            {f"{feature_prefix}_win_rate": None, f"{feature_prefix}_n": n},
            {f"{feature_prefix}_win_rate": f"未取得（サンプル不足: {n}件 < {min_rides}件）"},
        )
    return {f"{feature_prefix}_win_rate": win_rate, f"{feature_prefix}_n": n}, {}


def _filtered_past(all_rows: list[dict], filters: dict, as_of_date: str) -> list[dict]:
    as_of = parse_date(as_of_date)
    return [r for r in all_rows
            if all(r.get(k) == v for k, v in filters.items()) and parse_date(r["race_date"]) < as_of]


def jockey_course_stats(all_rows: list[dict], jockey_id: str, course_id: str,
                         as_of_date: str, min_rides: int = 5) -> tuple[dict, dict]:
    """騎手の「当該競馬場・距離・馬場状態」条件別成績(collection_spec.md必須項目、
    小規模・単発呼び出し向けO(n)線形走査)。"""
    past = _filtered_past(all_rows, {"jockey_id": jockey_id, "course_id": course_id}, as_of_date)
    return _win_rate_feature_dict(past, min_rides, "jockey_course")


def trainer_course_stats(all_rows: list[dict], trainer_id: str, course_id: str,
                          as_of_date: str, min_rides: int = 5) -> tuple[dict, dict]:
    """調教師の条件別成績(騎手版と対称、小規模・単発呼び出し向けO(n)線形走査)。"""
    past = _filtered_past(all_rows, {"trainer_id": trainer_id, "course_id": course_id}, as_of_date)
    return _win_rate_feature_dict(past, min_rides, "trainer_course")


def _safe_mul(a: float | None, b: float | None) -> float | None:
    """どちらかがNone(欠損)なら積もNoneにする(0で埋めると「欠損」と「本当に0」が
    区別できなくなるため、本ファイルの欠損方針を交互作用特徴量にも適用する)。"""
    if a is None or b is None:
        return None
    return a * b


def _interaction_features(feats: dict) -> tuple[dict, dict]:
    """PDCA#3(2026-11-29)で追加: 少数の吟味した交互作用特徴量(持ち主依頼
    「交互作用特徴量」)。全組み合わせの機械的な総当たりはせず、意味が解釈できる
    組だけに絞る(次元が増えすぎるとTrainサンプル数に対して過学習しやすくなるため)。
    """
    pairs = {
        # クラスを上げた馬ほど、生涯勝率の高さが「地力のある上昇」かどうかを区別する材料になる
        "class_change_x_win_rate": ("class_rank_change", "win_rate_lifetime"),
        # 距離が延びた馬が、同じ馬場でどれだけ安定した成績を残してきたか
        "distance_change_x_surface_form": ("distance_change", "same_surface_recent_avg_finish"),
        # 休養明けの馬の直近の絶対的な走力(avg_finish_last3)。休み明けの影響の強さは
        # 元の走力によって変わりうる、という仮説を検証する項
        "layoff_x_avg_finish": ("is_layoff_return", "avg_finish_last3"),
    }
    out_feats, out_missing = {}, {}
    for name, (a_key, b_key) in pairs.items():
        value = _safe_mul(feats.get(a_key), feats.get(b_key))
        out_feats[name] = value
        if value is None:
            out_missing[name] = f"未取得（{a_key}または{b_key}が欠損）"
    return out_feats, out_missing


def _build_sorted_index(pool_with_ord: list[tuple[int, dict]], key_fn) -> dict:
    """pool_with_ord((日付序数, 行)のリスト)を key_fn(行) でグルーピングし、
    各グループを日付序数昇順にソートして返す(bisect探索の前提条件)。
    """
    groups: dict = {}
    for o, r in pool_with_ord:
        groups.setdefault(key_fn(r), []).append((o, r))
    for k in groups:
        groups[k].sort(key=lambda t: t[0])
    return groups


def _past_before(index: dict, key, as_of_ord: int) -> list[dict]:
    """indexの該当グループから、日付序数がas_of_ord未満の行だけをO(log n)で取り出す。"""
    bucket = index.get(key)
    if not bucket:
        return []
    ords = [o for o, _ in bucket]
    cutoff = bisect.bisect_left(ords, as_of_ord)
    return [r for _, r in bucket[:cutoff]]


def build_feature_matrix(
    target_rows: list[dict],
    history_pool: list[dict] | None = None,
    min_jockey_rides: int = 5,
) -> list[dict]:
    """target_rowsの各行について1走=1行の特徴量を作る。
    history_pool(省略時はtarget_rows自身、後方互換)の中から「対象行の日付より
    厳密に前」のデータだけを使う。Train/Valid/Testに分割した後は、Valid・Testの
    特徴量にもTrain期間の履歴を正しく使わせるため、history_poolには分割前の
    全期間データを渡すこと(本ファイル冒頭のdocstring「性能・正確性上の注意」参照)。
    """
    if history_pool is None:
        history_pool = target_rows

    def ordinal(r: dict) -> int:
        return parse_date(r["race_date"]).toordinal()

    pool_with_ord = [(ordinal(r), r) for r in history_pool]
    horse_index = _build_sorted_index(pool_with_ord, lambda r: r["horse_id"])
    jockey_index = _build_sorted_index(pool_with_ord, lambda r: (r["jockey_id"], r.get("course_id")))
    trainer_index = _build_sorted_index(pool_with_ord, lambda r: (r["trainer_id"], r.get("course_id")))
    course_index = _build_sorted_index(pool_with_ord, lambda r: r.get("course_id"))

    def course_baseline(course_id, as_of_ord: int) -> tuple[float | None, float | None, int]:
        """course_id(競馬場+芝ダ+距離)での、as_of_ordより前の走破時間の平均・標準偏差。
        サンプルがMIN_COURSE_BASELINE_N件未満なら信頼できないとしてNoneを返す
        (data/backtest/kikuka_ev_lesson.mdの教訓=小サンプル統計のウィナーズカース対策)。
        """
        bucket = _past_before(course_index, course_id, as_of_ord)
        times = [r["finish_time_sec"] for r in bucket if r.get("finish_time_sec") is not None]
        n = len(times)
        if n < MIN_COURSE_BASELINE_N:
            return None, None, n
        mean = sum(times) / n
        var = sum((t - mean) ** 2 for t in times) / (n - 1)
        std = var**0.5
        return mean, (std if std > 1e-9 else None), n

    out = []
    for row in target_rows:
        as_of_ord = ordinal(row)
        as_of = row["race_date"]

        horse_past = _past_before(horse_index, row["horse_id"], as_of_ord)
        assert_no_leak(horse_past, as_of)
        form_feats, form_missing = _horse_form_from_past(horse_past, as_of, row)

        jockey_past = _past_before(jockey_index, (row["jockey_id"], row.get("course_id")), as_of_ord)
        jockey_feats, jockey_missing = _win_rate_feature_dict(jockey_past, min_jockey_rides, "jockey_course")

        trainer_past = _past_before(trainer_index, (row["trainer_id"], row.get("course_id")), as_of_ord)
        trainer_feats, trainer_missing = _win_rate_feature_dict(trainer_past, min_jockey_rides, "trainer_course")

        # コース・距離別の補正タイム指標(2026-11-29 PDCA#3追加): 馬の直近走の走破時間を、
        # その時点でのコース基準値(平均・標準偏差)で標準化した値の平均。
        # 高いほど「そのコース・距離で平均より速かった」ことを意味する。
        z_scores = []
        for r in horse_past[-3:]:
            r_course, r_time = r.get("course_id"), r.get("finish_time_sec")
            if r_course and r_time is not None:
                mean, std, _n = course_baseline(r_course, as_of_ord)
                if mean is not None and std is not None:
                    z_scores.append((mean - r_time) / std)
        if z_scores:
            speed_feats = {"course_adjusted_speed_index": sum(z_scores) / len(z_scores)}
            speed_missing = {}
        else:
            speed_feats = {"course_adjusted_speed_index": None}
            speed_missing = {
                "course_adjusted_speed_index": "未取得（コース基準値のサンプル不足または走破時間が無い）"
            }

        all_feats = {**form_feats, **jockey_feats, **trainer_feats, **speed_feats}
        interaction_feats, interaction_missing = _interaction_features(all_feats)

        out.append({
            "race_id": row["race_id"],
            "race_date": row["race_date"],
            "horse_id": row["horse_id"],
            "umaban": row.get("umaban"),
            "odds": row.get("odds"),
            "popularity": row.get("popularity"),
            "draw": row.get("draw"),
            **all_feats,
            **interaction_feats,
            "missing_reasons": {
                **form_missing, **jockey_missing, **trainer_missing, **speed_missing,
                **interaction_missing,
            },
            "target": target(row),
            "target_mod": target_mod(row),
        })

    # レース全体の展開負荷(PDCA#7、2026-11-30追加): このレースの出走馬のうち、
    # 直近の脚質(last_running_style、0=逃げ/1=先行)が分かっている馬の中で
    # 逃げ・先行馬が占める比率。高いほど「先行争いが激しくなりやすい(=差し・追込有利)」
    # という展開バイアスの代理指標。各馬個別の過去走ではなく「今回同走する相手の構成」
    # を見るため、レース単位で1回計算して同じレースの全行に同じ値を入れる
    # (全馬が同じ値を参照する、target_rows自身の脚質情報のみを使うのでリークではない
    # ——対象レースの発走前に確定している出走馬の過去走から導出するため——)。
    #
    # ⚠️ 既知の制約(PDCA#7、2026-11-30発見、PDCA_LOG.md参照): この値は同レースの
    # 全馬で同一になるため、レース内softmaxの線形モデル(race_model.
    # train_race_model_with_offset)では数学的に予測へ一切影響しない
    # (softmaxのシフト不変性により、全選択肢に同じ定数を加えても相対確率は
    # 変わらない)。LightGBM(木モデル)では他特徴量との非線形交互作用を通じて
    # わずかに影響する可能性があるが、線形モデルで真に活用するには馬自身の
    # 特徴量(例: 自身の脚質)との交互作用項として再実装する必要がある。
    by_race: dict[str, list[int]] = {}
    for i, row in enumerate(out):
        by_race.setdefault(row["race_id"], []).append(i)
    for idxs in by_race.values():
        styles = [out[i]["last_running_style"] for i in idxs if out[i].get("last_running_style") is not None]
        if styles:
            pace_load = sum(1 for s in styles if s in (0, 1)) / len(styles)
        else:
            pace_load = None
        for i in idxs:
            out[i]["race_pace_load_ratio"] = pace_load
            if pace_load is None:
                out[i]["missing_reasons"]["race_pace_load_ratio"] = (
                    "未取得（同レース全馬の脚質情報が無い）"
                )

        # 自馬の逃げ先行度×同レース他馬の逃げ先行頭数(PDCA#9、2026-11-30追加):
        # PDCA#7の教訓(レース単位特徴量は「馬ごとに異なる値」になる交互作用化が
        # 必須。レース内softmaxの線形モデルはシフト不変性により、全馬で同一値の
        # 特徴量には数学的に反応できない、PDCA_LOG.md参照)を踏まえた再実装。
        # own_is_front_runner(自身がlast_running_style=0/1(逃げ・先行)なら1、
        # 2/3(差し・追込)なら0)と、「自分を除く」同レースの逃げ・先行馬数の積。
        # 自身が逃げ・先行型のときだけ非ゼロになり、同型の相手が多いレースほど
        # 値が大きくなる(先行争いの激化=自身のペースへの悪影響の代理指標)。
        # 馬ごとに値が異なる(own_is_front_runnerが0/1で分岐し、他馬数の算出も
        # 自分自身を除くため)ため、線形softmaxモデルでも予測に影響できる。
        known_idxs = [i for i in idxs if out[i].get("last_running_style") is not None]
        n_front_total = sum(1 for i in known_idxs if out[i]["last_running_style"] in (0, 1))
        for i in idxs:
            style = out[i].get("last_running_style")
            if style is None or not known_idxs:
                out[i]["pace_pressure_interaction"] = None
                out[i]["missing_reasons"]["pace_pressure_interaction"] = (
                    "未取得（自身または同レース他馬の脚質情報が無い）"
                )
                continue
            own_is_front = 1 if style in (0, 1) else 0
            n_other_front = n_front_total - own_is_front
            out[i]["pace_pressure_interaction"] = float(own_is_front * n_other_front)
    return out


if __name__ == "__main__":
    import time

    # PDCA#13: 履歴の勝ち定義の既定は真の1着。以下の既存テストは「タイム差0.0秒の2着も勝ち」という旧仕様の
    # fixtureと期待値(win_rate_lifetime=2/3等)を検証しているため、期待値は書き換えずに旧モードで実行する。
    # 新仕様(既定)の期待値は、末尾の「PDCA#13」ブロックで別に検証する。
    assert HISTORY_WIN_LABEL == "target", "履歴の勝ち定義の既定は真の1着"
    HISTORY_WIN_LABEL = "target_mod"

    # 自己テスト用の合成データ(実データはfetch_historical_results.pyの担当)。
    # 馬Aは3走、馬Bは0走(新馬)という前提で、リーク無し・欠損明示を確認する。
    rows = [
        {"race_id": "r1", "race_date": "2023-01-01", "horse_id": "A", "umaban": 1,
         "jockey_id": "j1", "trainer_id": "t1", "draw": 1, "odds": 3.0, "popularity": 1,
         "course_id": "tokyo_turf_1600", "surface": "turf", "distance_m": 1600,
         "class_level": "未勝利", "weight_kg": 54.0, "passage": "10-9", "head_count": 16,
         "finish_time_sec": 95.0, "finish_position": 3, "time_diff_sec": 0.5, "body_weight_diff": 2},
        {"race_id": "r2", "race_date": "2023-02-01", "horse_id": "A", "umaban": 2,
         "jockey_id": "j1", "trainer_id": "t1", "draw": 2, "odds": 2.5, "popularity": 1,
         "course_id": "tokyo_turf_1600", "surface": "turf", "distance_m": 1600,
         "class_level": "未勝利", "weight_kg": 54.0, "passage": "3-3", "head_count": 14,
         "finish_time_sec": 94.0, "finish_position": 1, "time_diff_sec": -0.3, "body_weight_diff": -4},
        {"race_id": "r3", "race_date": "2023-03-01", "horse_id": "A", "umaban": 3,
         "jockey_id": "j2", "trainer_id": "t1", "draw": 3, "odds": 4.0, "popularity": 2,
         "course_id": "tokyo_dirt_1600", "surface": "dirt", "distance_m": 1600,
         "class_level": "1勝クラス", "weight_kg": 56.0, "passage": "5-4", "head_count": 12,
         "finish_time_sec": 97.0, "finish_position": 2, "time_diff_sec": 0.0, "body_weight_diff": 0},
        # 対象走: 馬Aの4走目。r1-r3のみを使って特徴量が作られるべき(r3自身とその後は含めない)。
        # r3(1勝クラス・ダート1600・騎手j2・斤量56.0)から、クラス昇級・距離延長・
        # 馬場replace・騎手乗替り・斤量増が全て起きる設定にしている
        {"race_id": "r4", "race_date": "2023-04-01", "horse_id": "A", "umaban": 4,
         "jockey_id": "j1", "trainer_id": "t1", "draw": 4, "odds": 2.0, "popularity": 1,
         "course_id": "tokyo_turf_2000", "surface": "turf", "distance_m": 2000,
         "class_level": "2勝クラス", "weight_kg": 57.0, "passage": "6-5", "head_count": 10,
         "finish_time_sec": 120.0, "finish_position": 1, "time_diff_sec": -0.5, "body_weight_diff": 1},
        # 馬B: 新馬(過去走無し)
        {"race_id": "r4", "race_date": "2023-04-01", "horse_id": "B", "umaban": 5,
         "jockey_id": "j2", "trainer_id": "t2", "draw": 5, "odds": 50.0, "popularity": 8,
         "course_id": "tokyo_turf_2000", "surface": "turf", "distance_m": 2000,
         "class_level": "2勝クラス", "weight_kg": 55.0, "passage": "8-8", "head_count": 10,
         "finish_time_sec": 122.0, "finish_position": 8, "time_diff_sec": 1.2, "body_weight_diff": None},
    ]
    today_row_a4 = next(r for r in rows if r["race_id"] == "r4" and r["horse_id"] == "A")

    # 対象走(r4)はsurface="turf"なので、same_surface_recent_avg_finishはr1,r2(ともにturf、
    # 着3・着1)の平均2.0になるはず(r3はdirtなので対象外)
    feats_a, missing_a = horse_form_features(rows, "A", "2023-04-01", today_row=today_row_a4)
    assert feats_a["n_past_races"] == 3, f"馬Aの対象走時点での過去走数は3のはず: {feats_a}"
    assert feats_a["avg_finish_last3"] == (3 + 1 + 2) / 3
    assert feats_a["days_since_last_race"] == 31, "2023-03-01から2023-04-01は31日"
    # r3は同着(time_diff_sec=0.0)なのでtarget_modでは勝ちとして数えるはず -> 3走中2勝
    assert feats_a["win_rate_lifetime"] == 2 / 3, f"同着を勝ちに数えるとwin_rateは2/3のはず: {feats_a}"
    # 前走(r3、ダート)の着順・タイム差がそのまま入るはず
    assert feats_a["last_finish_position"] == 2 and feats_a["last_time_diff_sec"] == 0.0, feats_a
    assert feats_a["same_surface_recent_avg_finish"] == 2.0, feats_a
    # PDCA#3: r3(1勝クラス・ダート1600・j2・斤量56.0) → r4(2勝クラス・芝2000・j1・斤量57.0)
    assert feats_a["class_rank_change"] == 1, f"1勝クラス→2勝クラスは+1のはず: {feats_a}"
    assert feats_a["distance_change"] == 400, f"1600→2000は+400のはず: {feats_a}"
    assert feats_a["surface_change"] == 1, "dirt→turfは馬場替わり(1)のはず"
    assert feats_a["jockey_switch"] == 1, "j2→j1は騎手乗替り(1)のはず"
    assert feats_a["weight_kg_change"] == 1.0, f"56.0→57.0は+1.0のはず: {feats_a}"
    assert feats_a["is_layoff_return"] == 0, "中31日は休養明け(90日以上)ではないはず"
    # r3のpassage="5-4"、head_count=12 → 5/12≈0.417 → rel<=0.5の帯(style=1)
    assert feats_a["last_running_style"] == 1, f"5/12の相対位置は脚質コード1のはず: {feats_a}"
    assert missing_a == {}, f"馬Aは過去走・今日の情報が十分あり欠損は無いはず: {missing_a}"
    print(f"馬Aの特徴量(2023-04-01時点、PDCA#3特徴量含む): {feats_a}")

    # today_row省略時はPDCA#3特徴量が欠損になるはず(後方互換の確認)
    feats_a_none, missing_a_none = horse_form_features(rows, "A", "2023-04-01", today_row=None)
    assert feats_a_none["same_surface_recent_avg_finish"] is None
    assert feats_a_none["class_rank_change"] is None and "class_rank_change" in missing_a_none
    assert feats_a_none["distance_change"] is None and "distance_change" in missing_a_none
    print("today_row省略時: same_surface_recent_avg_finish・PDCA#3特徴量が欠損になることを確認")

    # running_style_from_passage / class_rank の単体確認
    assert running_style_from_passage("1-1", 16) == 0, "先頭付近(1/16)は逃げ・先行(0)のはず"
    assert running_style_from_passage("15-15", 16) == 3, "最後方付近(15/16)は追い込み(3)のはず"
    assert running_style_from_passage(None, 16) is None
    assert running_style_from_passage("3-3", 0) is None, "出走頭数0は不正な入力として欠損扱い"
    assert class_rank({"grade": "G1"}) == 7 and class_rank({"grade": "G3"}) == 5
    assert class_rank({"class_level": "オープン"}) == 4
    assert class_rank({"class_level": "1勝クラス"}) < class_rank({"class_level": "オープン"})
    assert class_rank({}) is None, "グレード・クラスいずれも無ければ欠損のはず"
    print("running_style_from_passage/class_rank: 単体の境界値・欠損ケースを確認")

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

    # build_feature_matrix 全体の自己テスト(history_pool省略=後方互換、全行を自分自身の
    # プールとして使う従来動作): 対象走自身の情報が特徴量に混ざっていないか
    matrix = build_feature_matrix(rows, min_jockey_rides=2)
    row_a4 = next(m for m in matrix if m["race_id"] == "r4" and m["horse_id"] == "A")
    assert row_a4["n_past_races"] == 3, "対象走(r4)自身を過去走数に数えてはいけない"
    assert row_a4["target"] == 1 and row_a4["target_mod"] == 1, "r4は単独1着なのでtarget=target_mod=1"
    row_b4 = next(m for m in matrix if m["race_id"] == "r4" and m["horse_id"] == "B")
    assert row_b4["target"] == 0 and row_b4["missing_reasons"]["avg_finish_last3"]
    # 交互作用特徴量: class_rank_change(1)×win_rate_lifetime(2/3)=0.667、
    # distance_change(400)×same_surface_recent_avg_finish(2.0)=800、
    # is_layoff_return(0、欠損ではなく「休養明けでない」という値)×avg_finish_last3(2.0)=0.0
    assert abs(row_a4["class_change_x_win_rate"] - 2 / 3) < 1e-9, row_a4
    assert row_a4["distance_change_x_surface_form"] == 800.0, row_a4
    assert row_a4["layoff_x_avg_finish"] == 0.0, (
        "is_layoff_return=0は欠損ではなく実値なので、積も0.0(Noneではない)になるはず"
    )
    assert row_b4["class_change_x_win_rate"] is None, "馬Bは過去走が無く交互作用項も欠損のはず"
    print("交互作用特徴量: class_rank_change×win_rate_lifetime等が正しく計算されることを確認")
    print(f"build_feature_matrix(history_pool省略): {len(matrix)}行生成、対象走自身の混入無しを確認")

    # race_pace_load_ratio(PDCA#7、2026-11-30追加)の自己テスト: 同じレースの全行で
    # 値が一致し、last_running_styleから手計算した値と一致することを確認
    r4_rows = [m for m in matrix if m["race_id"] == "r4"]
    pace_values = {m["race_pace_load_ratio"] for m in r4_rows}
    assert len(pace_values) == 1, f"同じレースの全馬で同じ値のはず: {pace_values}"
    styles_r4 = [m["last_running_style"] for m in r4_rows if m.get("last_running_style") is not None]
    expected_pace = (
        sum(1 for s in styles_r4 if s in (0, 1)) / len(styles_r4) if styles_r4 else None
    )
    assert pace_values.pop() == expected_pace, (
        f"last_running_styleからの手計算と一致しないはず: r4_rows={r4_rows}"
    )
    print(f"race_pace_load_ratio: レース内で値が一致し、手計算({expected_pace})と一致することを確認")

    # pace_pressure_interaction(PDCA#9)の自己テスト: 全レースで、自馬の先行フラグ×自分以外の
    # 先行馬数の手計算と一致し、(先行型・差し型が混在するレースでは)馬ごとに値が異なること
    n_mixed = 0
    for rid in {m["race_id"] for m in matrix}:
        rr = [m for m in matrix if m["race_id"] == rid]
        known = [m for m in rr if m.get("last_running_style") is not None]
        n_front = sum(1 for m in known if m["last_running_style"] in (0, 1))
        for m in rr:
            if m.get("last_running_style") is None:
                assert m["pace_pressure_interaction"] is None
                continue
            own = 1 if m["last_running_style"] in (0, 1) else 0
            assert m["pace_pressure_interaction"] == float(own * (n_front - own)), (rid, m)
        if len({m["pace_pressure_interaction"] for m in known}) > 1:
            n_mixed += 1
    print(f"pace_pressure_interaction: 全レースで手計算と一致(馬ごとに値が分かれるレース{n_mixed}件)")

    # history_poolを明示的に分離するケース(Valid/Test用の正しい使い方)の回帰テスト:
    # r1-r3を「Train」、r4を「Test」とみなし、Testの特徴量を作る際にhistory_poolとして
    # 全データ(r1-r4)を渡すと、Train期間の過去走(r1-r3)が正しく見えるはず
    # (2026-11-29に発見したバグ: history_poolを対象行自身に限定すると、Testの馬Aは
    # 「過去走0件の新馬」に誤判定されていた)
    test_only_rows = [r for r in rows if r["race_id"] == "r4"]
    matrix_isolated = build_feature_matrix(test_only_rows, history_pool=test_only_rows, min_jockey_rides=2)
    row_a4_isolated = next(m for m in matrix_isolated if m["horse_id"] == "A")
    assert row_a4_isolated["n_past_races"] == 0, (
        "history_poolをTest自身に限定した場合、r1-r3が見えず誤って新馬扱いになるはず"
        "(これが修正前のバグの再現)"
    )
    matrix_full_pool = build_feature_matrix(test_only_rows, history_pool=rows, min_jockey_rides=2)
    row_a4_full_pool = next(m for m in matrix_full_pool if m["horse_id"] == "A")
    assert row_a4_full_pool["n_past_races"] == 3, (
        f"history_poolに全期間(r1-r4)を渡せば、Train期間のr1-r3が正しく過去走として"
        f"見えるはず: {row_a4_full_pool}"
    )
    print("build_feature_matrix(history_pool分離): Train期間の履歴がTest特徴量に正しく反映されることを確認"
          "(history_pool省略時は従来通り新馬誤判定になることも再現確認)")

    # 性能確認: 1万行規模でも数秒以内に終わることを確認(O(n^2)の素朴実装では終わらない規模)
    perf_rows = []
    for i in range(2000):
        for leg in range(5):  # 1頭5走、計1万行
            perf_rows.append({
                "race_id": f"perf_r{i}_{leg}", "race_date": f"2024-{(leg % 12) + 1:02d}-{(i % 27) + 1:02d}",
                "horse_id": f"h{i}", "jockey_id": f"j{i % 50}", "trainer_id": f"t{i % 30}",
                "course_id": "tokyo_turf_1600", "surface": "turf", "draw": (i % 8) + 1,
                "odds": 3.0, "popularity": 1, "finish_position": (leg % 10) + 1, "time_diff_sec": 0.3,
                "body_weight_diff": 0,
            })
    t0 = time.monotonic()
    perf_matrix = build_feature_matrix(perf_rows, history_pool=perf_rows, min_jockey_rides=5)
    elapsed = time.monotonic() - t0
    assert len(perf_matrix) == len(perf_rows)
    assert elapsed < 15.0, f"1万行規模が{elapsed:.1f}秒かかっている(インデックス方式が機能していない可能性)"
    print(f"性能確認: {len(perf_rows)}行を{elapsed:.2f}秒で処理(O(n^2)なら数万秒オーダーのはず)")

    # course_adjusted_speed_index の正確性確認: 「ctest」コースに26件の走破時間を積み、
    # 対象馬Zの直前走(時間90.0、基準値より速い)がどのくらいのz-scoreになるかを、
    # 独立に計算した期待値と比較する(サンプル数26>=MIN_COURSE_BASELINE_N=20を満たす)
    filler_rows = [
        {"race_id": f"filler{i}", "race_date": "2024-01-01", "horse_id": f"filler_h{i}",
         "jockey_id": f"fj{i}", "trainer_id": f"ft{i}", "draw": 1, "course_id": "ctest",
         "surface": "turf", "finish_time_sec": 95.0 if i % 2 == 0 else 105.0,
         "finish_position": 1, "time_diff_sec": 0.0, "popularity": 1, "odds": 3.0}
        for i in range(25)
    ]
    horse_z_past = {
        "race_id": "raceZ_past", "race_date": "2024-01-15", "horse_id": "Z",
        "jockey_id": "jz", "trainer_id": "tz", "draw": 1, "course_id": "ctest",
        "surface": "turf", "finish_time_sec": 90.0,
        "finish_position": 1, "time_diff_sec": 0.0, "popularity": 1, "odds": 3.0,
    }
    horse_z_target = {
        "race_id": "raceZ_target", "race_date": "2024-02-01", "horse_id": "Z",
        "jockey_id": "jz", "trainer_id": "tz", "draw": 1, "course_id": "ctest",
        "surface": "turf", "finish_position": None, "time_diff_sec": None,
        "popularity": 1, "odds": 3.0,
    }
    speed_history_pool = filler_rows + [horse_z_past, horse_z_target]
    speed_matrix = build_feature_matrix(
        [horse_z_target], history_pool=speed_history_pool, min_jockey_rides=1
    )
    all_times = [r["finish_time_sec"] for r in filler_rows] + [90.0]
    expected_mean = sum(all_times) / len(all_times)
    expected_var = sum((t - expected_mean) ** 2 for t in all_times) / (len(all_times) - 1)
    expected_std = expected_var**0.5
    expected_z = (expected_mean - 90.0) / expected_std
    actual_z = speed_matrix[0]["course_adjusted_speed_index"]
    assert actual_z is not None, "サンプル26件(>=20)あるのでNoneにならないはず"
    assert abs(actual_z - expected_z) < 1e-9, (
        f"course_adjusted_speed_indexが独立計算の期待値と一致しない: {actual_z} vs {expected_z}"
    )
    print(f"course_adjusted_speed_index: 26件のコース基準値からのz-score={actual_z:.4f}が"
          f"独立計算の期待値と一致することを確認(馬Zの直前走は基準より速いので正の値)")

    # サンプル不足(MIN_COURSE_BASELINE_N=20未満)の場合はNone(未取得)になるはず
    small_pool = filler_rows[:10] + [horse_z_past, horse_z_target]  # 計11件(<20)
    small_matrix = build_feature_matrix([horse_z_target], history_pool=small_pool, min_jockey_rides=1)
    assert small_matrix[0]["course_adjusted_speed_index"] is None, (
        "コース基準値のサンプルが20件未満なら信頼できないとしてNoneになるはず"
    )
    assert "course_adjusted_speed_index" in small_matrix[0]["missing_reasons"]
    print("course_adjusted_speed_index: サンプル不足(11件<20件)ではNone(未取得)になることを確認")

    # PDCA#13: 履歴の勝ち定義を真の1着(既定)に戻して検証する。fixtureの馬Aは
    # r1=3着, r2=1着, r3=2着(time_diff 0.0秒のハナ差) → 旧定義では2/3勝、真の1着では1/3勝。
    HISTORY_WIN_LABEL = "target"
    feats_true, _ = horse_form_features(rows, "A", "2023-04-01", today_row=today_row_a4)
    assert feats_true["win_rate_lifetime"] == 1 / 3, f"真の1着ならハナ差の2着(r3)は勝ちに数えず1/3のはず: {feats_true}"
    # 騎手j1(tokyo_turf_1600: r1=3着, r2=1着)・調教師t1(同)はr3を含まないので不変(1/2)
    jt, _ = jockey_course_stats(rows, "j1", "tokyo_turf_1600", "2023-04-01", min_rides=2)
    tt, _ = trainer_course_stats(rows, "t1", "tokyo_turf_1600", "2023-04-01", min_rides=2)
    assert jt["jockey_course_win_rate"] == 1 / 2 and tt["trainer_course_win_rate"] == 1 / 2
    # 騎手j2(r3のみ: 2着・time_diff 0.0)はmin_rides=1でのコース別勝率: 旧定義1.0、真の1着0.0
    j2_true, _ = jockey_course_stats(rows, "j2", "tokyo_dirt_1600", "2023-04-01", min_rides=1)
    assert j2_true["jockey_course_win_rate"] == 0.0, j2_true
    HISTORY_WIN_LABEL = "target_mod"
    j2_old, _ = jockey_course_stats(rows, "j2", "tokyo_dirt_1600", "2023-04-01", min_rides=1)
    assert j2_old["jockey_course_win_rate"] == 1.0, "旧モード(再現用)ではハナ差の2着も勝ち"
    HISTORY_WIN_LABEL = "target"
    matrix_true = build_feature_matrix(rows, min_jockey_rides=2)
    a4_true = next(m for m in matrix_true if m["race_id"] == "r4" and m["horse_id"] == "A")
    assert abs(a4_true["class_change_x_win_rate"] - 1 / 3) < 1e-9, a4_true["class_change_x_win_rate"]
    assert a4_true["target"] == 1 and a4_true["target_mod"] == 1, "目的変数列は両方残る(再現用)"
    # 未来情報の混入が無いこと: 履歴勝率は対象日より厳密に前の行のみ(r4自身=1着を数えていない)
    assert a4_true["win_rate_lifetime"] == 1 / 3, "対象走r4自身(1着)を履歴の勝ちに数えてはいけない"
    print("PDCA#13: 履歴勝率は既定で真の1着(馬A 1/3、旧モードで2/3)、騎手・調教師・交互作用項も追随、対象走自身は含まれないことを確認")
    HISTORY_WIN_LABEL = "target"

    print("build_features.py 自己テストすべてOK")
