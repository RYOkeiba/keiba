#!/usr/bin/env python3
"""backfill-grade-class: 2023/2025年キャッシュに欠けているgrade/class_levelを、
個別レース結果ページの再取得なしに補完する(持ち主依頼、2026-11-29)。

背景: historical_races.jsonは生HTMLを保持しないため(README記載の既知の制約)、
2023/2025分は grade/class_level 抽出ロジックが入る前に取得されたデータで
両フィールドが欠損している(2024は3.4%のみ一部欠損、取得時期の過渡期分)。
個別レースページの再取得は13,000件超のリクエストを要するが、
db.netkeiba.com/race/list/{date}/ の日次一覧ページ1枚には、その日の全レースへの
リンクの title属性に「レース名(GI)」のような等級表記や「2歳未勝利」等の
クラス表記がまとめて載っている(実データで確認済み、.cache/sample_db_list.html参照)。
day_race_index.jsonに記録済みの日付(約313日)だけを再取得すれば済むため、
個別ページ再取得より二桁近く軽い。

設計方針:
- fetch_historical_results.BASHO_CODE_NAMES(01〜10)でJRA以外(地方競馬・海外)を除外する
  (fetch_race_ids_for_dateと同じフィルタ、重複実装を避けるためそちらの定数を再利用)。
- 既存のgrade/class_levelがNoneの場合のみ上書きする(現在値がある方を優先、誤って
  実測結果ページ由来の正確な値を日次一覧由来の簡易値で壊さないため)。
- 1日ごとに保存する(fetch_historical_results.backfillと同じ、中断耐性のため)。
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from fetch_historical_results import (  # noqa: E402
    BASHO_CODE_NAMES,
    DAY_LIST_URL,
    RACE_CACHE_PATH,
    load_json_cache,
    save_json_cache,
)
from fetch_netkeiba import fetch as netkeiba_fetch  # noqa: E402

# 日次一覧のtitle属性に出る等級表記: ローマ数字(GI/GII/GIII)、障害重賞は先頭にJ.が付く
# (例: J.GI)。結果ページ側のgrade表記(G1/G2/G3)に合わせて正規化する。
ROMAN_TO_ARABIC = {"III": "3", "II": "2", "I": "1"}
GRADE_TITLE_RE = re.compile(r"\((?:J\.?)?G(I{1,3})\)")

# クラス(条件戦)表記。結果ページ側のclass_level抽出(parse_race_metadata)と同じラベルに揃える。
# 日次一覧では「2歳未勝利」「3歳以上1勝クラス」のように年齢条件が前置される他、
# 「柏崎特別(1勝)」のように重賞ではない特別競走名+括弧書きのクラスでも出る。
CLASS_DIRECT_RE = re.compile(
    r"(新馬|未勝利|1勝クラス|2勝クラス|3勝クラス|500万下|1000万下|1600万下)"
)
CLASS_PAREN_RE = re.compile(r"\((\d)勝\)")
# オープン格(重賞ではないが最上位条件): 日次一覧では「(OP)」「(L)」(Listed)と表記される。
OPEN_CLASS_RE = re.compile(r"\((?:OP|L)\)")


def parse_grade_class_from_title(title_text: str) -> tuple[str | None, str | None]:
    """日次一覧ページのリンクtitle属性1件からgrade/class_levelを抽出する。"""
    grade_m = GRADE_TITLE_RE.search(title_text)
    if grade_m:
        return f"G{ROMAN_TO_ARABIC[grade_m.group(1)]}", None

    class_m = CLASS_DIRECT_RE.search(title_text)
    if class_m:
        return None, class_m.group(1)

    paren_m = CLASS_PAREN_RE.search(title_text)
    if paren_m:
        n = paren_m.group(1)
        label = {"1": "1勝クラス", "2": "2勝クラス", "3": "3勝クラス"}.get(n)
        return None, label

    if OPEN_CLASS_RE.search(title_text):
        return None, "オープン"

    return None, None


def parse_day_list_grade_class(html: str) -> dict[str, tuple[str | None, str | None]]:
    """日次一覧ページ全体から、JRA(BASHO_CODE_NAMES)のrace_idごとのgrade/class_levelを取る。"""
    if BeautifulSoup is None:
        raise RuntimeError("beautifulsoup4がインストールされていません")
    soup = BeautifulSoup(html, "html.parser")
    out: dict[str, tuple[str | None, str | None]] = {}
    for a in soup.select('a[href*="/race/"]'):
        href = a.get("href", "")
        m = re.search(r"/race/(\d{12})", href)
        if not m:
            continue
        race_id = m.group(1)
        if race_id[4:6] not in BASHO_CODE_NAMES:
            continue
        title_text = a.get("title") or a.get_text(strip=True)
        out[race_id] = parse_grade_class_from_title(title_text)
    return out


DONE_DATES_CACHE_PATH = Path(__file__).resolve().parent / ".cache" / "grade_class_done_dates.json"


def backfill_grade_class(
    dates: list[str],
    race_cache_path: Path = RACE_CACHE_PATH,
    fetch_fn=netkeiba_fetch,
    save_every: int = 1,
    done_dates_path: Path | None = DONE_DATES_CACHE_PATH,
) -> dict:
    """day_race_index.jsonに記録済みの日付群について日次一覧を再取得し、
    historical_races.json中で該当するrace_idのgrade/class_levelが未設定(None)の
    場合のみ補完する。既存の値は上書きしない。戻り値は件数の集計。

    done_dates_path: 処理済みの日付を記録するファイル(中断・再実行時に同じ日を
    再取得しないため、run_backfill.pyのインクリメンタル保存と同じ考え方)。
    Noneなら記録しない(自己テスト等で毎回全件処理したい場合)。
    """
    races = load_json_cache(race_cache_path)
    done_dates = set(load_json_cache(done_dates_path)) if done_dates_path else set()
    n_filled_grade = 0
    n_filled_class = 0
    n_dates_done = 0
    n_dates_skipped = 0
    n_dates_failed = 0

    for i, date_str in enumerate(dates):
        if date_str in done_dates:
            n_dates_skipped += 1
            continue

        yyyymmdd = date_str.replace("-", "")
        try:
            html = fetch_fn(DAY_LIST_URL.format(yyyymmdd=yyyymmdd))
            day_info = parse_day_list_grade_class(html)
        except Exception as e:
            print(f"  [skip] {date_str}: 取得/解析失敗 ({e})", file=sys.stderr)
            n_dates_failed += 1
            continue

        # 2026-11-30修正(最終レビューで発覚): day_infoが0件の場合、ページ構造変更や
        # エラーページ(HTTPステータスは200でも内容が空)の可能性がある。この日付を
        # done_datesに入れてしまうと、以後の実行で永久に再試行されなくなり、本来
        # 補完できたはずのgrade/class_levelが欠けたまま固定されてしまう。
        # 0件は「失敗」として扱い、再試行対象として残す(races.keys()に該当日のレースが
        # 実在する既知のケースでのみ、この判定を行う: このバックフィルはキャッシュ済み
        # レースの補完専用であり、新規日付の列挙はしないため、day_race_index.jsonに
        # 載っている日付は基本的に1件以上のJRAレースがあったはずという前提に基づく)。
        if not day_info:
            print(f"  [skip] {date_str}: 日次一覧からJRAレースを1件も解析できなかった"
                  "(ページ構造変更等の疑い。再試行対象として残す)", file=sys.stderr)
            n_dates_failed += 1
            continue

        for race_id, (grade, class_level) in day_info.items():
            race = races.get(race_id)
            if race is None:
                continue  # このバックフィルはキャッシュ済みレースの補完のみ行う(新規追加はしない)
            if race.get("grade") is None and grade is not None:
                race["grade"] = grade
                n_filled_grade += 1
            if race.get("class_level") is None and class_level is not None:
                race["class_level"] = class_level
                n_filled_class += 1

        done_dates.add(date_str)
        n_dates_done += 1
        if (i + 1) % save_every == 0:
            save_json_cache(races, race_cache_path)
            if done_dates_path:
                save_json_cache(sorted(done_dates), done_dates_path)

    save_json_cache(races, race_cache_path)
    if done_dates_path:
        save_json_cache(sorted(done_dates), done_dates_path)
    return {
        "n_dates_done": n_dates_done,
        "n_dates_skipped": n_dates_skipped,
        "n_dates_failed": n_dates_failed,
        "n_filled_grade": n_filled_grade,
        "n_filled_class": n_filled_class,
    }


if __name__ == "__main__":
    # 自己テスト: ネットワークなしで、既存のサンプルHTML(.cache/sample_db_list.html、
    # 実際にnetkeiba.comから取得・保存済みのfixture)を使って解析ロジックのみ検証する。
    sample_path = Path(__file__).resolve().parent / ".cache" / "sample_db_list.html"
    assert sample_path.exists(), "サンプルHTMLが見つからない(自己テストにはfixtureが必要)"
    sample_html = sample_path.read_text(encoding="utf-8")

    parsed = parse_day_list_grade_class(sample_html)
    assert parsed, "サンプルHTMLから1件も解析できなかった"
    print(f"parse_day_list_grade_class: {len(parsed)}件のJRA race_idを解析")

    # 実データで確認済みの具体ケース(.cache/sample_db_list.html中)で検証する
    assert parsed.get("202504040401") == (None, "未勝利"), parsed.get("202504040401")
    assert parsed.get("202504040405") == (None, "新馬"), parsed.get("202504040405")
    assert parsed.get("202504040404") == (None, "1勝クラス"), parsed.get("202504040404")
    assert parsed.get("202504040409") == (None, "1勝クラス"), parsed.get("202504040409")  # 柏崎特別(1勝)
    assert parsed.get("202504040410") == (None, "2勝クラス"), parsed.get("202504040410")  # 村上特別(2勝)
    assert parsed.get("202505040911") == (None, "オープン"), parsed.get("202505040911")  # 神無月S(OP)
    assert parsed.get("202508030911") == ("G1", None), parsed.get("202508030911")  # 菊花賞(GI)
    print("parse_day_list_grade_class: 実データ既知ケース(未勝利/新馬/1勝/2勝/OP/G1)すべて一致")

    # NAR/地方競馬(BASHO_CODE_NAMES外、例: コード35=盛岡)が除外されていることを確認
    assert "202535102601" not in parsed, "地方競馬のrace_idが除外されていない"
    print("parse_day_list_grade_class: JRA以外(地方競馬コード)の除外を確認")

    # 単体のtitle文字列パーサも直接確認(J.G1障害重賞の正規化)
    assert parse_grade_class_from_title("中山大障害(J.GI)") == ("G1", None)
    assert parse_grade_class_from_title("ベルドゥニュイ賞(GIII)") == ("G3", None)
    assert parse_grade_class_from_title("障害3歳以上未勝利") == (None, "未勝利")
    assert parse_grade_class_from_title("C2") == (None, None)  # 地方競馬特有のクラス表記は対象外
    print("parse_grade_class_from_title: GIII/J.GI正規化・未知クラス表記の安全なNone化を確認")

    # backfill_grade_class: 既存値を上書きしないことを一時キャッシュで確認(ネットワークなし)
    import tempfile

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_cache_path = Path(tmp_dir) / "historical_races.json"
        fake_races = {
            "202508030911": {"race_id": "202508030911", "grade": None, "class_level": None},
            "202504040401": {"race_id": "202504040401", "grade": None, "class_level": "未勝利"},  # 既存値あり
            "202599999999": {"race_id": "202599999999", "grade": None, "class_level": None},  # 一覧に無いID
        }
        save_json_cache(fake_races, tmp_cache_path)

        def fake_fetch(url):
            assert "20251026" in url, f"日付がURLに正しく埋め込まれていない: {url}"
            return sample_html

        tmp_done_path = Path(tmp_dir) / "grade_class_done_dates.json"
        result = backfill_grade_class(
            ["2025-10-26"], race_cache_path=tmp_cache_path, fetch_fn=fake_fetch,
            done_dates_path=tmp_done_path,
        )
        assert result["n_filled_grade"] == 1, result
        assert result["n_filled_class"] == 0, result  # 202504040401は既存値"未勝利"があるため上書きしない

        merged = load_json_cache(tmp_cache_path)
        assert merged["202508030911"]["grade"] == "G1"
        assert merged["202504040401"]["class_level"] == "未勝利"  # 変わっていない
        assert merged["202599999999"]["grade"] is None  # 一覧に無いIDは触れない
        print("backfill_grade_class: 既存値を上書きしない・一覧に無いIDを無視することを確認")

    # 回帰テスト(2026-11-30、最終レビューで発見): 日次一覧からJRAレースが
    # 1件も解析できなかった日付は、done_datesに記録されず再試行対象として
    # 残ることを確認(ページ構造変更等でサイレントに取りこぼさないため)
    with tempfile.TemporaryDirectory() as tmp_dir2:
        tmp_cache_path2 = Path(tmp_dir2) / "historical_races.json"
        save_json_cache({"202508030911": {"race_id": "202508030911", "grade": None, "class_level": None}},
                         tmp_cache_path2)
        tmp_done_path2 = Path(tmp_dir2) / "grade_class_done_dates.json"

        def empty_fetch(url):
            return "<html><body>JRAセクション無しの空ページ</body></html>"

        result_empty = backfill_grade_class(
            ["2025-10-26"], race_cache_path=tmp_cache_path2, fetch_fn=empty_fetch,
            done_dates_path=tmp_done_path2,
        )
        assert result_empty["n_dates_done"] == 0 and result_empty["n_dates_failed"] == 1, result_empty
        done_dates_saved = load_json_cache(tmp_done_path2)
        assert "2025-10-26" not in done_dates_saved, (
            "0件解析の日付はdone_datesに記録されず、再試行対象として残るはず"
        )
        print("backfill_grade_class: JRAレースが0件解析の日付はdone_datesに記録せず"
              "再試行対象として残すことを確認")

    print("backfill_grade_class.py 自己テストすべてOK")
