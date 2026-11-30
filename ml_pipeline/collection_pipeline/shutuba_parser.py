#!/usr/bin/env python3
"""shutuba-parser: race.netkeiba.com/race/shutuba.html(出馬表、発走前ページ)の解析。

実HTML検証の経緯(2026-11-30、持ち主承認の設計案に基づきSubagent委任で調査):
- 2026-12-05以降の未来日は`db.netkeiba.com/race/list/{date}/`に該当race_idが
  まだ1件も現れなかった(出走登録がまだ公開されていないため)。したがって
  「本当の未来レース」でのオッズ・取消/除外表示・馬体重未発表表示は
  **このセッションではまだ検証できていない**(下記「既知の未検証事項」参照)。
  race_idの当て推量は一切していない(CLAUDE.md/本ファイル群の方針を厳守)。
- 代わりに、確実に実在するrace_id(2026-11-22、発走済み)のshutuba.htmlを取得し、
  構造そのもの(セレクタ・HTML階層)を確認した。発走済みページでもshutuba.htmlの
  構造(出馬表テーブル)自体は変わらず表示される(オッズ/人気欄だけがプレースホルダ
  "---.-"/"**"になる)。検証に使った生HTMLは`.cache/_shutuba_probe_*.html`に保存。
- `fetch_historical_results.py`のparse_race_result_htmlと同じ落とし穴(多重テーブル
  混入)がここにも存在する: `tr.HorseList`は出馬表テーブル(`table.ShutubaTable`)
  以外に予測ラップテーブル(`table.PredictRap_Table`)にも同じクラスで出現する。
  ただし出馬表テーブルだけが`ShutubaTable`という単独クラスを持つため、
  `table.ShutubaTable`(複合クラスでなく単一クラス指定)でスコープを絞れば
  予測テーブルは混入しない(実際に確認済み: PredictRap_Tableは'ShutubaTable'
  クラスを持たない)。

## 既知の未検証事項(実装時・運用開始前に要再確認)
- 本当に未来の(オッズ公表後の)出馬表での、単勝オッズ・人気の実際の表示形式
  (`span[id^=odds-N_MM]`・`span[id^=ninki-N_MM]`のid規則自体は確認済みだが、
  実際の数値表示を見たことがない)。
- 取消・除外・乗り替わりが発生した馬の表示(該当馬が無いレースしか見ていないため、
  クラス名やテキストパターンは未確認)。このパーサは「オッズが数値として
  パースできない馬がいる」場合、その馬のoddsをNoneにするのみで、取消/除外の
  判定自体は行わない。collection_pipeline/config.pyの
  `SAFETY_SKIP_MAX_MISSING_ODDS_RATIO`(オッズ欠損率が閾値を超えたら安全スキップ)に
  委ねる設計とし、誤った決め打ちをしない。
- 出馬表時点で馬体重が未発表の場合の表示(発走済みページでは実測値が出るため未確認)。
"""
from __future__ import annotations

import os
import re
import sys

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _require_bs4() -> None:
    if BeautifulSoup is None:
        raise RuntimeError("beautifulsoup4がインストールされていません")


def parse_shutuba_metadata(html: str) -> dict:
    """レース単位のメタ情報(race_name/date/surface/distance/kai/basho/day/
    head_count/grade/class_level)を取る。fetch_historical_results.parse_race_metadataと
    同じ抽出ロジック(title/RaceData01/RaceData02)を出馬表ページ向けに再実装したもの
    (出馬表・結果ページで要素の位置・クラス名は共通であることを実HTML確認済み)。
    """
    _require_bs4()
    soup = BeautifulSoup(html, "html.parser")

    title_text = soup.title.get_text() if soup.title else ""
    date_m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", title_text)
    race_date = (
        f"{date_m.group(1)}-{int(date_m.group(2)):02d}-{int(date_m.group(3)):02d}"
        if date_m else None
    )

    name_el = soup.select_one("h1.RaceName")
    race_name = name_el.get_text(strip=True) if name_el else None

    grade_m = re.search(r"\((J\.?G[1-3]|G[1-3])\)", title_text)
    grade = grade_m.group(1).replace(".", "") if grade_m else None

    rd1 = soup.select_one("div.RaceData01")
    rd1_text = rd1.get_text(" ", strip=True) if rd1 else ""
    surf_m = re.search(r"(芝|ダ)(\d+)m", rd1_text)
    surface = {"芝": "turf", "ダ": "dirt"}.get(surf_m.group(1)) if surf_m else None
    distance_m = int(surf_m.group(2)) if surf_m else None
    time_m = re.search(r"(\d{1,2}):(\d{2})発走", rd1_text)
    post_time = (
        f"{race_date}T{int(time_m.group(1)):02d}:{time_m.group(2)}:00"
        if time_m and race_date else None
    )

    rd2 = soup.select_one("div.RaceData02")
    rd2_text = rd2.get_text(" ", strip=True) if rd2 else ""
    kbd_m = re.search(r"(\d+)回\s*(\S+?)\s*(\d+)日目", rd2_text)
    kai, basho, day = kbd_m.groups() if kbd_m else (None, None, None)
    head_m = re.search(r"(\d+)頭", rd2_text)
    head_count = int(head_m.group(1)) if head_m else None
    class_m = re.search(
        r"(新馬|未勝利|1勝クラス|2勝クラス|3勝クラス|500万下|1000万下|1600万下|オープン)",
        rd2_text,
    )
    class_level = class_m.group(1) if class_m else None

    course_id = f"{basho}_{surface}_{distance_m}" if basho and surface and distance_m else None

    return {
        "race_name": race_name, "race_date": race_date, "post_time": post_time,
        "surface": surface, "distance_m": distance_m, "kai": kai, "basho": basho, "day": day,
        "head_count": head_count, "course_id": course_id,
        "grade": grade, "class_level": class_level,
    }


def _parse_odds(text: str) -> float | None:
    """span[id^=odds-]のテキストを数値に変換する。未発表時の'---.-'等、数値として
    パースできない表示は欠損(None)として扱う(取消/除外の判定は行わない、
    本ファイル冒頭の「既知の未検証事項」参照)。
    """
    text = text.strip()
    try:
        return float(text)
    except ValueError:
        return None


def _parse_popularity(text: str) -> int | None:
    text = text.strip()
    return int(text) if text.isdigit() else None


def parse_shutuba_horses(html: str) -> list[dict]:
    """出走馬テーブル(table.ShutubaTable)を解析する。table.ShutubaTableは単一クラス
    (複合クラス指定ではない)でスコープを絞ることで、予測ラップテーブル
    (table...PredictRap_Table、同じtr.HorseListクラスを使うが'ShutubaTable'クラスを
    持たない)の混入を避ける(fetch_historical_results.pyの多重テーブル混入対策と同じ考え方)。
    """
    _require_bs4()
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("table.ShutubaTable")
    if table is None:
        return []

    horses = []
    for row in table.select("tr.HorseList"):
        tds = row.find_all("td")
        if len(tds) < 9:
            continue  # 必須列が無い行は出走馬行ではない(多重防御)

        waku_text = tds[0].get_text(strip=True)
        umaban_text = tds[1].get_text(strip=True)

        horse_a = row.select_one("td.HorseInfo a")
        horse_m = re.search(r"/horse/(\w+)", horse_a.get("href", "")) if horse_a else None
        horse_name = horse_a.get("title") or (horse_a.get_text(strip=True) if horse_a else None)

        barei_td = row.select_one("td.Barei")
        sexage_text = barei_td.get_text(strip=True) if barei_td else ""
        sex = sexage_text[0] if sexage_text else None
        age = int(sexage_text[1:]) if sexage_text[1:].isdigit() else None

        # 斤量はBarei列の直後(同じTxt_C列が複数あるため、Bareiからの相対位置で特定する。
        # 本ファイル冒頭docstring参照、クラス名のみでは一意に特定できないため)
        weight_carried_td = barei_td.find_next_sibling("td") if barei_td else None
        weight_carried_text = weight_carried_td.get_text(strip=True) if weight_carried_td else ""

        jockey_a = row.select_one("td.Jockey a")
        jockey_m = re.search(r"/jockey/result/recent/(\w+)/", jockey_a.get("href", "")) if jockey_a else None

        trainer_a = row.select_one("td.Trainer a")
        trainer_m = re.search(r"/trainer/result/recent/(\w+)/", trainer_a.get("href", "")) if trainer_a else None

        # 実HTML確認済みの注意点(2026-11-30): 初出走等で前走との比較が無い場合、
        # 括弧内が数値でなく'前計不'等のテキストになる(例:"438 (前計不)")。
        # この場合もbody_weight(先頭の数値)は取れるが、body_weight_diffはNoneにする
        # (非数値を無理に整数変換しない)。
        weight_td = row.select_one("td.Weight")
        weight_text = weight_td.get_text(strip=True) if weight_td else ""
        weight_m = re.match(r"(\d+)\s*\(([^)]*)\)", weight_text)
        weight_diff_raw = weight_m.group(2) if weight_m else None
        weight_diff_m = re.fullmatch(r"[+-]?\d+", weight_diff_raw) if weight_diff_raw else None

        odds_span = row.select_one('span[id^="odds-"]')
        ninki_span = row.select_one('span[id^="ninki-"]')

        horses.append({
            "draw": int(waku_text) if waku_text.isdigit() else None,
            "umaban": int(umaban_text) if umaban_text.isdigit() else None,
            "horse_id": horse_m.group(1) if horse_m else None,
            "horse_name": horse_name,
            "sex": sex,
            "age": age,
            "weight_kg": float(weight_carried_text) if _is_float(weight_carried_text) else None,
            "jockey_id": jockey_m.group(1) if jockey_m else None,
            "jockey_name": jockey_a.get_text(strip=True) if jockey_a else None,
            "trainer_id": trainer_m.group(1) if trainer_m else None,
            "trainer_name": trainer_a.get_text(strip=True) if trainer_a else None,
            "body_weight": int(weight_m.group(1)) if weight_m else None,
            "body_weight_diff": int(weight_diff_m.group(0)) if weight_diff_m else None,
            "odds": _parse_odds(odds_span.get_text()) if odds_span else None,
            "popularity": _parse_popularity(ninki_span.get_text()) if ninki_span else None,
        })
    return horses


def _is_float(text: str) -> bool:
    try:
        float(text)
        return True
    except ValueError:
        return False


SHUTUBA_URL = "https://race.netkeiba.com/race/shutuba.html?race_id={race_id}"


def fetch_shutuba_snapshot(race_id: str, fetch_fn) -> dict:
    """指定race_idの出馬表ページを取得し、メタ情報+出走馬一覧を1つの辞書で返す。
    fetch_fnはscripts/fetch_netkeiba.fetch相当(レート制限込みのHTTP取得関数)を注入する
    (自己テストではモックに差し替えられるようにする、fetch_historical_results.pyと同じ設計)。
    """
    html = fetch_fn(SHUTUBA_URL.format(race_id=race_id))
    meta = parse_shutuba_metadata(html)
    horses = parse_shutuba_horses(html)
    return {"race_id": race_id, **meta, "horses": horses}


if __name__ == "__main__":
    import json
    from pathlib import Path

    if BeautifulSoup is None:
        print("beautifulsoup4が無いため自己テストをスキップします", file=sys.stderr)
        sys.exit(0)

    fixture_dir = Path(__file__).resolve().parent / "fixtures"
    fixtures = [
        ("_shutuba_probe_202608050611.html", {
            # G1レースはgrade="G1"かつclass_level="オープン"が同時に出る
            # (RaceData02に両方の表記が含まれる、実HTML確認済み。
            # build_features.class_rank()はgrade優先でclass_levelを無視するため実害無し)
            "race_name": "マイルCS", "grade": "G1", "class_level": "オープン",
            "surface": "turf", "distance_m": 1600, "basho": "京都", "head_count": 18,
            "post_time": "2026-11-22T15:40:00",
        }),
        ("_shutuba_probe_202605050501.html", {
            "race_name": "2歳未勝利", "grade": None, "class_level": "未勝利",
            "surface": "dirt", "distance_m": 1300, "basho": "東京", "head_count": 16,
            "post_time": "2026-11-22T09:50:00",
        }),
    ]

    for fname, expected in fixtures:
        path = fixture_dir / fname
        assert path.exists(), f"実データ固定サンプルが見つからない(自己テストにはfixtureが必要): {path}"
        html = path.read_text(encoding="utf-8", errors="ignore")

        meta = parse_shutuba_metadata(html)
        for key, val in expected.items():
            assert meta.get(key) == val, f"{fname}: {key}={meta.get(key)!r} (期待値 {val!r})"
        print(f"parse_shutuba_metadata({fname}): {expected} すべて一致")

        horses = parse_shutuba_horses(html)
        assert len(horses) == expected["head_count"], (
            f"{fname}: 出走馬数が頭数と一致しない: {len(horses)} vs {expected['head_count']}"
        )
        # 全馬、horse_id/jockey_id/trainer_id/draw/umaban/weight_kgが取れていること
        # (発走済みページなので斤量は必ず確定済みのはず)
        for h in horses:
            assert h["horse_id"], f"{fname}: horse_idが欠損: {h}"
            assert h["jockey_id"], f"{fname}: jockey_idが欠損: {h}"
            assert h["trainer_id"], f"{fname}: trainer_idが欠損: {h}"
            assert h["draw"] is not None and h["umaban"] is not None, f"{fname}: draw/umabanが欠損: {h}"
            assert h["weight_kg"] is not None, f"{fname}: weight_kg(斤量)が欠損: {h}"
            assert h["body_weight"] is not None, f"{fname}: body_weight(馬体重)が欠損: {h}"
            # body_weight_diffは「前計不」等の非数値表記ならNoneが正しい(本ファイルの
            # docstring参照)。ここではint or Noneのどちらかであることだけ確認する。
            assert h["body_weight_diff"] is None or isinstance(h["body_weight_diff"], int), (
                f"{fname}: body_weight_diffが想定外の型: {h}"
            )
        print(f"parse_shutuba_horses({fname}): {len(horses)}頭、必須フィールドの欠損なしを確認")

        # オッズ/人気はこのfixtureでは未発表プレースホルダのため、全馬Noneになるはず
        # (このセッションでは未来レースの実オッズをまだ検証できていない、docstring参照)
        assert all(h["odds"] is None for h in horses), (
            f"{fname}: 発走済み(オッズ非公開状態)のfixtureなのにoddsが取れている箇所がある"
        )
        print(f"parse_shutuba_horses({fname}): oddsプレースホルダ('---.-'等)を正しくNone扱いしたことを確認")

    # 予測ラップテーブル(PredictRap_Table)混入防止の確認:
    # table.ShutubaTable単体スコープで、tr.HorseListの全体数(18+2=20件)より少ないことを確認
    html = (Path(__file__).resolve().parent / "fixtures" / "_shutuba_probe_202608050611.html").read_text(encoding="utf-8", errors="ignore")
    soup_check = BeautifulSoup(html, "html.parser")
    all_horselist_rows = soup_check.select("tr.HorseList")
    assert len(all_horselist_rows) == 20, (
        f"このfixtureはShutubaTable(18)+PredictRap_Table(2)=20行のはず: {len(all_horselist_rows)}"
    )
    scoped = parse_shutuba_horses(html)
    assert len(scoped) == 18, (
        f"table.ShutubaTableへのスコープ絞り込みが効いていない(予測テーブル混入の疑い): {len(scoped)}"
    )
    print("parse_shutuba_horses: 予測ラップテーブル(PredictRap_Table)の混入防止を確認(20行→18行)")

    print(json.dumps(parse_shutuba_horses(html)[0], ensure_ascii=False, indent=2))

    # fetch_shutuba_snapshot: モックfetch_fn(ネットワーク不使用)での統合動作確認
    def mock_fetch(url):
        assert "race_id=202608050611" in url, f"URL組み立てが想定と違う: {url}"
        return html

    snapshot = fetch_shutuba_snapshot("202608050611", mock_fetch)
    assert snapshot["race_id"] == "202608050611"
    assert snapshot["grade"] == "G1"
    assert len(snapshot["horses"]) == 18
    print("fetch_shutuba_snapshot: race_id+メタ情報+出走馬一覧を1つの辞書に統合することを確認(モック)")

    print("collection_pipeline/shutuba_parser.py 自己テストすべてOK")
