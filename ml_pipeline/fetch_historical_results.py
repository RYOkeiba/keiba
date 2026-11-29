#!/usr/bin/env python3
"""fetch-historical-results: 大規模過去データ取得パイプライン(race.netkeiba.com + db.netkeiba.com)。

設計方針(ユーザー依頼セクション2「莫大な過去データの学習とスケーリング方針」):
- race_idは当て推量で生成しない。db.netkeiba.com/race/list/{YYYYMMDD}/ という、
  カレンダー日付から「その日に実在したレースのrace_id一覧」を返す実在ページを使い、
  実際に開催されたレースだけを対象にする(2026-11-29、このセッションで実際に
  アクセス確認済み。race_id=202508030911が含まれることを確認済み)。
- セレクタ(table#All_Result_Table, tr.HorseList等)はすべて実HTML
  (ml_pipeline/.cache/sample_result.html、2025年菊花賞の実ページ)を取得して
  目視確認した上で実装している。**重要な落とし穴**: tr.HorseListクラスは、
  レース結果テーブル以外にもラップタイム分析テーブル(RapSummary_Table /
  LapSummary_Table)で再利用されており、`table#All_Result_Table`配下に
  スコープを絞らずに`soup.select("tr.HorseList")`すると、優勝馬のラップ分析行まで
  誤って「結果行」として混入する(18頭立てのはずが21行検出される事故を
  このセッションで実際に発見・修正した)。
- 取得は2段階: ①日付→その日のrace_id一覧(db.netkeiba.com、1日1リクエスト)、
  ②race_id→レース結果(race.netkeiba.com、1レース1リクエスト)。
  両方をJSONキャッシュに保存し、再開可能にする(同じURLを再取得しない)。
- 本番の仮想投資(data/races/)・prediction_prompt.mdには一切影響しない
  (別ディレクトリ・別キャッシュ・別スクリプト。ml_pipeline/README.md参照)。

⚠️ 既知の制約:
- 対象日は「土曜・日曜」のみに限定している(generate_weekend_dates)。
  JRAは平日開催(祝日等)も一部あるため、完全な網羅ではない
  (次の改善候補として明記。v0はこの簡略化を許容する)。
- 競馬場コード(BASHO_CODE_NAMES)は02桁コードと場名の対応表だが、
  実データで確認済みなのは「08=京都」のみ(2025年菊花賞で確認)。他のコードは
  一般に知られるJRAの場コードを記載しているが、このセッションでは未検証
  (使う前に実データでの再確認を推奨)。
- 着差(margin)は本来、クビ・ハナ・3/4等の符号的な単位で表示され、
  秒換算は誤差を持つ。本実装では着差テキストの解釈はせず、
  各馬のfinish_time_secを1着のfinish_time_secと直接比較して
  time_diff_secを計算する(同着はtime_diff_sec==0.0として現れる、
  build_features.pyのtarget_mod判定と整合)。
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from fetch_netkeiba import fetch as netkeiba_fetch  # noqa: E402

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

CACHE_DIR = Path(__file__).resolve().parent / ".cache"
RACE_CACHE_PATH = CACHE_DIR / "historical_races.json"
DAY_INDEX_CACHE_PATH = CACHE_DIR / "day_race_index.json"

RACE_RESULT_URL = "https://race.netkeiba.com/race/result.html?race_id={race_id}"
DAY_LIST_URL = "https://db.netkeiba.com/race/list/{yyyymmdd}/"

# 2026-11-29確認: 08=京都は実データ(2025年菊花賞)で確認済み。他は一般に知られる
# JRA場コードだが本セッションでは未検証(使用前に実データでの再確認を推奨)。
BASHO_CODE_NAMES = {
    "01": "札幌", "02": "函館", "03": "福島", "04": "新潟", "05": "東京",
    "06": "中山", "07": "中京", "08": "京都", "09": "阪神", "10": "小倉",
}


def _require_bs4() -> None:
    if BeautifulSoup is None:
        raise RuntimeError("bs4が必要です")


def parse_time_to_sec(text: str) -> float | None:
    """"3:04.0"(分:秒)または"58.3"(秒のみ)をfloat秒に変換する。"""
    text = (text or "").strip()
    if not text:
        return None
    m = re.match(r"^(?:(\d+):)?(\d+(?:\.\d+)?)$", text)
    if not m:
        return None
    minutes = int(m.group(1)) if m.group(1) else 0
    seconds = float(m.group(2))
    return minutes * 60 + seconds


def parse_race_metadata(html: str) -> dict:
    """race.netkeiba.com/race/result.html のレース単位メタ情報を取る。"""
    _require_bs4()
    soup = BeautifulSoup(html, "html.parser")

    title_text = soup.title.get_text() if soup.title else ""
    date_m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", title_text)
    race_date = (
        f"{date_m.group(1)}-{int(date_m.group(2)):02d}-{int(date_m.group(3)):02d}"
        if date_m else None
    )

    name_el = soup.select_one("div.RaceList_NameBox h1")
    race_name = name_el.get_text(strip=True) if name_el else None

    # 等級(G1/G2/G3、障害重賞J.G1-3は平地重賞ではないため区別する)。2026-11-29追加:
    # G3以上限定での再評価(持ち主依頼)に必要。<title>の「菊花賞(G1) 結果・払戻 | ...」
    # という表記から抽出する(実データで確認済みのパターン)。
    grade_m = re.search(r"\((J\.?G[1-3]|G[1-3])\)", title_text)
    grade = grade_m.group(1).replace(".", "") if grade_m else None

    rd1 = soup.select_one("div.RaceData01")
    rd1_text = rd1.get_text(" ", strip=True) if rd1 else ""
    surf_m = re.search(r"(芝|ダ)(\d+)m", rd1_text)
    surface = {"芝": "turf", "ダ": "dirt"}.get(surf_m.group(1)) if surf_m else None
    distance_m = int(surf_m.group(2)) if surf_m else None
    weather_span = rd1.select_one("span.Icon_Weather") if rd1 else None
    weather = weather_span.get("aria-label") if weather_span else None
    cond_span = rd1.select_one("span[class^=Item0]") if rd1 else None
    track_condition_raw = cond_span.get_text(strip=True) if cond_span else None

    rd2 = soup.select_one("div.RaceData02")
    rd2_text = rd2.get_text(" ", strip=True) if rd2 else ""
    kbd_m = re.search(r"(\d+)回\s*(\S+?)\s*(\d+)日目", rd2_text)
    kai, basho, day = kbd_m.groups() if kbd_m else (None, None, None)
    head_m = re.search(r"(\d+)頭", rd2_text)
    head_count = int(head_m.group(1)) if head_m else None

    # クラス(条件戦の格付け)。2026-11-29追加: クラス昇降級特徴量に使う。
    # JRAの一般的な条件クラス名称(新馬・未勝利・N勝クラス、旧称500万下等・オープン)を
    # 検索する。重賞(G1-3)はgradeで別途判定済みなのでここでは拾わなくてよい。
    class_m = re.search(
        r"(新馬|未勝利|1勝クラス|2勝クラス|3勝クラス|500万下|1000万下|1600万下|オープン)",
        rd2_text,
    )
    class_level = class_m.group(1) if class_m else None

    course_id = f"{basho}_{surface}_{distance_m}" if basho and surface and distance_m else None

    return {
        "race_name": race_name, "race_date": race_date, "surface": surface,
        "distance_m": distance_m, "weather": weather, "track_condition_raw": track_condition_raw,
        "kai": kai, "basho": basho, "day": day, "head_count": head_count, "course_id": course_id,
        "grade": grade, "class_level": class_level,
    }


def parse_race_result_html(html: str) -> list[dict]:
    """race.netkeiba.com/race/result.html の確定結果テーブルをパースする。
    table#All_Result_Table にスコープを絞る(docstring冒頭の落とし穴を参照)。
    """
    _require_bs4()
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("table#All_Result_Table")
    if table is None:
        return []

    horses = []
    for row in table.select("tr.HorseList"):
        rank_td = row.find("td", class_="Result_Num")
        # 注意: bs4のclass_コールバックは複数値クラスの各トークンを個別の文字列として渡すため
        # (例: class="Num Waku5" -> "Num"→"Waku5"→"Num Waku5"の順に呼ばれる)、
        # c自体をリストとして反復してはいけない(c.startswith判定にすること)。
        waku_td = row.find("td", class_=lambda c: c and c.startswith("Waku"))
        umaban_td = row.find("td", class_=lambda c: c and "Num" in c and "Txt_C" in c)
        horse_a = row.select_one("td.Horse_Info a")
        sexage_td = row.find("td", class_=lambda c: c and "Horse_Info" in c and "Txt_C" in c)
        weight_carried_td = row.find("td", class_="Jockey_Info")
        jockey_a = row.select_one("td.Jockey a")
        time_tds = row.find_all("td", class_=lambda c: c and "Time" in c)
        odds_tds = row.find_all("td", class_=lambda c: c and "Odds" in c)
        ninki_td = next((t for t in odds_tds if t.get("class") and "Txt_C" in t.get("class")), None)
        odds_td = next((t for t in odds_tds if t.get("class") and "Txt_R" in t.get("class")), None)
        passage_td = row.find("td", class_="PassageRate")
        trainer_a = row.select_one("td.Trainer a")
        body_weight_td = row.find("td", class_="Weight")

        # 必須項目が無い行は結果行ではない(RapSummary_Table等の混入に対する多重防御)
        if not (rank_td and horse_a and umaban_td):
            continue

        rank_text = rank_td.get_text(strip=True)
        horse_m = re.search(r"/horse/(\w+)", horse_a.get("href", ""))
        sexage_text = sexage_td.get_text(strip=True) if sexage_td else ""
        sex = sexage_text[0] if sexage_text else None
        age = int(sexage_text[1:]) if sexage_text[1:].isdigit() else None

        jockey_m = re.search(r"/jockey/result/recent/(\w+)/", jockey_a.get("href", "")) if jockey_a else None
        trainer_m = re.search(r"/trainer/result/recent/(\w+)/", trainer_a.get("href", "")) if trainer_a else None

        weight_text = body_weight_td.get_text(strip=True) if body_weight_td else ""
        weight_m = re.match(r"(\d+)\(([+-]?\d+)\)", weight_text)

        finish_time_sec = parse_time_to_sec(time_tds[0].get_text(strip=True)) if len(time_tds) > 0 else None
        last_3f_sec = parse_time_to_sec(time_tds[2].get_text(strip=True)) if len(time_tds) > 2 else None

        umaban_text = umaban_td.get_text(strip=True)
        waku_text = waku_td.get_text(strip=True) if waku_td else ""
        ninki_text = ninki_td.get_text(strip=True) if ninki_td else ""
        odds_text = odds_td.get_text(strip=True) if odds_td else ""

        horses.append({
            "finish_position": int(rank_text) if rank_text.isdigit() else None,
            "finish_position_raw": rank_text,
            "draw": int(waku_text) if waku_text.isdigit() else None,
            "umaban": int(umaban_text) if umaban_text.isdigit() else None,
            "horse_id": horse_m.group(1) if horse_m else None,
            "horse_name": horse_a.get_text(strip=True),
            "sex": sex,
            "age": age,
            "weight_kg": float(weight_carried_td.get_text(strip=True)) if weight_carried_td else None,
            "jockey_id": jockey_m.group(1) if jockey_m else None,
            "jockey_name": jockey_a.get_text(strip=True) if jockey_a else None,
            "trainer_id": trainer_m.group(1) if trainer_m else None,
            "trainer_name": trainer_a.get_text(strip=True) if trainer_a else None,
            "finish_time_sec": finish_time_sec,
            "last_3f_sec": last_3f_sec,
            "passage": passage_td.get_text(strip=True) if passage_td else None,
            "popularity": int(ninki_text) if ninki_text.isdigit() else None,
            "odds": float(odds_text) if odds_text else None,
            "body_weight": int(weight_m.group(1)) if weight_m else None,
            "body_weight_diff": int(weight_m.group(2)) if weight_m else None,
        })

    winner_times = [h["finish_time_sec"] for h in horses
                    if h["finish_position"] == 1 and h["finish_time_sec"] is not None]
    winner_time = winner_times[0] if winner_times else None
    for h in horses:
        if winner_time is not None and h["finish_time_sec"] is not None:
            h["time_diff_sec"] = round(h["finish_time_sec"] - winner_time, 3)
        else:
            h["time_diff_sec"] = None
    return horses


def fetch_race_ids_for_date(date_str: str, fetch_fn=netkeiba_fetch) -> list[str]:
    """db.netkeiba.com/race/list/{YYYYMMDD}/ から、その日に実在したrace_id一覧を取る。
    race_idを当て推量で生成しない(本ファイルの設計方針を参照)。

    ⚠️ 重要(2026-11-29発見): このページはJRA(中央競馬・10場)だけでなく地方競馬(NAR)の
    レースも同じ形式のrace_idで返す(例: 2025-10-26には04・05・08=JRA以外に
    35・54・55・65等のコードも混在していた)。CLAUDE.mdの対象は「JRA平地重賞」のため、
    BASHO_CODE_NAMES(01〜10)に無いコードは除外する。
    """
    yyyymmdd = date_str.replace("-", "")
    html = fetch_fn(DAY_LIST_URL.format(yyyymmdd=yyyymmdd))
    all_ids = sorted(set(re.findall(r"/race/(\d{12})", html)))
    return [rid for rid in all_ids if rid[4:6] in BASHO_CODE_NAMES]


def generate_weekend_dates(start_date: str, end_date: str) -> list[str]:
    """start_date〜end_date(両端含む)の土曜・日曜を列挙する(ISO日付文字列)。
    JRAは平日開催(祝日等)も一部あるため完全な網羅ではない(既知の制約、本ファイルのdocstring参照)。
    """
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    out = []
    d = start
    while d <= end:
        if d.weekday() in (5, 6):  # 5=土, 6=日
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def load_json_cache(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def save_json_cache(cache: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def backfill(
    start_date: str,
    end_date: str,
    request_budget: int,
    race_cache_path: Path = RACE_CACHE_PATH,
    day_cache_path: Path = DAY_INDEX_CACHE_PATH,
    fetch_fn=netkeiba_fetch,
) -> dict:
    """指定期間の土日について、日付→race_id一覧→レース結果の順に取得する。
    request_budget: このコール1回で消費するリクエスト数の上限(netkeiba側への負荷を
    小分けにするため。数万〜数十万件規模の全量バックフィルは、このbackfill()を
    何度も呼び直す(=何度もセッション/バックグラウンドジョブを回す)ことを前提とした設計)。
    キャッシュ済みの日付・race_idは再取得しない(再開可能)。
    """
    race_cache = load_json_cache(race_cache_path)
    day_cache = load_json_cache(day_cache_path)
    requests_used = 0
    fetched_races = 0
    failed: list[dict] = []

    # 2026-11-29追記: 数千リクエスト規模・2時間近い長時間実行を想定するため、
    # 最後に1回だけ保存するのではなく、日付単位でインクリメンタルに保存する。
    # バックグラウンドジョブがタイムアウト等で途中終了しても、それまでの成果が
    # 失われず、次回呼び出し時にそこから再開できるようにする(再開可能性の実効性確保)。
    for d in generate_weekend_dates(start_date, end_date):
        if requests_used >= request_budget:
            break
        if d not in day_cache:
            try:
                day_cache[d] = fetch_race_ids_for_date(d, fetch_fn=fetch_fn)
                requests_used += 1
                save_json_cache(day_cache, day_cache_path)
            except Exception as e:  # noqa: BLE001 — 1日の失敗で全体を止めない
                failed.append({"date": d, "stage": "day_list", "error": str(e)})
                continue

        for race_id in day_cache[d]:
            if requests_used >= request_budget:
                break
            if race_id in race_cache:
                continue
            try:
                html = fetch_fn(RACE_RESULT_URL.format(race_id=race_id))
                meta = parse_race_metadata(html)
                horses = parse_race_result_html(html)
                race_cache[race_id] = {"race_id": race_id, **meta, "horses": horses}
                fetched_races += 1
            except Exception as e:  # noqa: BLE001
                failed.append({"date": d, "race_id": race_id, "stage": "race_result", "error": str(e)})
            requests_used += 1
        save_json_cache(race_cache, race_cache_path)  # 1日分終わるごとにチェックポイント保存

    save_json_cache(race_cache, race_cache_path)
    save_json_cache(day_cache, day_cache_path)
    return {
        "requests_used": requests_used,
        "fetched_races": fetched_races,
        "failed": failed,
        "race_cache_size": len(race_cache),
        "day_cache_size": len(day_cache),
    }


def cache_to_feature_rows(race_cache: dict) -> list[dict]:
    """historical_races.jsonのキャッシュを、build_features.pyが期待する
    1走=1行のスキーマ(race_id/race_date/horse_id/jockey_id/...)に変換する。
    """
    rows = []
    for race_id, race in race_cache.items():
        if not race.get("race_date"):
            continue  # 日付不明のレースはリーク監査に使えないため除外
        for h in race.get("horses", []):
            if not h.get("horse_id"):
                continue
            rows.append({
                "race_id": race_id,
                "race_date": race["race_date"],
                "horse_id": h["horse_id"],
                "umaban": h.get("umaban"),
                "jockey_id": h.get("jockey_id") or "unknown",
                "trainer_id": h.get("trainer_id") or "unknown",
                "draw": h.get("draw"),
                "course_id": race.get("course_id") or "unknown",
                "surface": race.get("surface"),  # build_features.pyの芝/ダート別集計に使う
                "distance_m": race.get("distance_m"),
                "grade": race.get("grade"),  # G3以上限定評価等のフィルタに使う
                "class_level": race.get("class_level"),  # クラス昇降級特徴量に使う
                "head_count": race.get("head_count"),  # 脚質(通過順の相対位置)判定に使う
                "odds": h.get("odds"),
                "popularity": h.get("popularity"),
                "finish_position": h.get("finish_position"),
                "time_diff_sec": h.get("time_diff_sec"),
                "finish_time_sec": h.get("finish_time_sec"),  # コース補正タイム指標に使う
                "last_3f_sec": h.get("last_3f_sec"),
                "passage": h.get("passage"),  # 脚質判定に使う(例: "15-14-8-4")
                "weight_kg": h.get("weight_kg"),  # 斤量増減特徴量に使う
                "body_weight_diff": h.get("body_weight_diff"),
            })
    return rows


if __name__ == "__main__":
    import tempfile

    if BeautifulSoup is None:
        print("bs4が無いため自己テストをスキップします", file=sys.stderr)
        sys.exit(0)

    # 実HTML(ml_pipeline/.cache/sample_result.html、2025年菊花賞)の構造を元にした
    # 最小限の再現フィクスチャ。実ネットワークは使わない。
    # 意図的に RapSummary_Table 側にも tr.HorseList を1行混ぜて、
    # table#All_Result_Table へのスコープ限定が機能するか(混入防止)を検証する。
    MOCK_RESULT_HTML = """
    <html><head><title>テスト賞(G1) 結果・払戻 | 2025年10月26日 京都11R レース情報(JRA) - netkeiba</title></head>
    <body>
    <div class="RaceList_NameBox"><h1>テスト賞</h1></div>
    <div class="RaceData01">15:40発走 /<span> 芝3000m</span> 右 外 A
      / <span aria-label="小雨" class="Icon_Weather Weather03" role="img" title="小雨"></span>
      <span class="Item03"> 稍</span></div>
    <div class="RaceData02">3回 京都 9日目 サラ系３歳 オープン 18頭 本賞金:20000万円</div>
    <table id="All_Result_Table">
      <tr class="HorseList">
        <td class="Result_Num">1</td>
        <td class="Num Waku5">5</td>
        <td class="Num Txt_C">9</td>
        <td class="Horse_Info"><a href="https://db.netkeiba.com/horse/2022105001">テストホース1</a></td>
        <td class="Horse_Info Txt_C">牡3</td>
        <td class="Jockey_Info">57.0</td>
        <td class="Jockey"><a href="https://db.netkeiba.com/jockey/result/recent/01088/">テスト騎手1</a></td>
        <td class="Time">3:04.0</td>
        <td class="Time"></td>
        <td class="Odds BgYellow Txt_C">1</td>
        <td class="Odds Txt_R">3.8</td>
        <td class="Time BgYellow">35.0</td>
        <td class="PassageRate">15-14-8-4</td>
        <td class="Trainer"><a href="https://db.netkeiba.com/trainer/result/recent/01137/">テスト調教師1</a></td>
        <td class="Weight">456(-12)</td>
      </tr>
      <tr class="HorseList">
        <td class="Result_Num">2</td>
        <td class="Num Waku7">7</td>
        <td class="Num Txt_C">15</td>
        <td class="Horse_Info"><a href="https://db.netkeiba.com/horse/2022105002">テストホース2</a></td>
        <td class="Horse_Info Txt_C">牡3</td>
        <td class="Jockey_Info">57.0</td>
        <td class="Jockey"><a href="https://db.netkeiba.com/jockey/result/recent/01234/">テスト騎手2</a></td>
        <td class="Time">3:04.3</td>
        <td class="Time">2</td>
        <td class="Odds BgBlue02 Txt_C">2</td>
        <td class="Odds Txt_R">4.3</td>
        <td class="Time BgOrange">35.2</td>
        <td class="PassageRate">17-17-12-8</td>
        <td class="Trainer"><a href="https://db.netkeiba.com/trainer/result/recent/05678/">テスト調教師2</a></td>
        <td class="Weight">508(-2)</td>
      </tr>
    </table>
    <div class="RapSummary_Table_Area">
      <table class="RapSummary_Table">
        <tr class="HorseList"><td class="Result_Num">1</td><td>テストホース1のラップ分析(結果行ではない)</td></tr>
      </table>
    </div>
    </body></html>
    """

    meta = parse_race_metadata(MOCK_RESULT_HTML)
    assert meta["race_date"] == "2025-10-26", meta
    assert meta["race_name"] == "テスト賞", meta
    assert meta["surface"] == "turf" and meta["distance_m"] == 3000, meta
    assert meta["weather"] == "小雨" and meta["track_condition_raw"] == "稍", meta
    assert meta["kai"] == "3" and meta["basho"] == "京都" and meta["day"] == "9", meta
    assert meta["head_count"] == 18, meta
    assert meta["course_id"] == "京都_turf_3000", meta
    assert meta["grade"] == "G1", meta
    assert meta["class_level"] == "オープン", meta
    print(f"parse_race_metadata: {meta}")

    # class_level抽出の追加ケース: 「3歳未勝利」のような表記から正しく拾えるか確認
    maiden_meta = parse_race_metadata(
        '<html><head><title>3歳未勝利 結果・払戻 | 2025年1月5日 中山1R'
        'レース情報(JRA) - netkeiba</title></head>'
        '<body><div class="RaceData02">1回 中山 1日目 サラ系３歳 未勝利 芝・ダ 16頭</div></body></html>'
    )
    assert maiden_meta["class_level"] == "未勝利", maiden_meta
    print(f"class_level抽出(未勝利ケース): {maiden_meta['class_level']}")

    horses = parse_race_result_html(MOCK_RESULT_HTML)
    assert len(horses) == 2, (
        f"table#All_Result_Table配下の2頭だけを取るべき(RapSummary側の1行を"
        f"誤って混入させていないか): {len(horses)}件"
    )
    h1, h2 = horses
    assert h1["horse_id"] == "2022105001" and h1["draw"] == 5 and h1["umaban"] == 9
    assert h1["jockey_id"] == "01088" and h1["trainer_id"] == "01137"
    assert h1["body_weight"] == 456 and h1["body_weight_diff"] == -12
    assert h1["finish_position"] == 1 and h1["time_diff_sec"] == 0.0, (
        "1着自身のtime_diff_secは0.0のはず"
    )
    assert h2["finish_position"] == 2
    assert abs(h2["time_diff_sec"] - 0.3) < 1e-6, (
        f"2着の時間差は3:04.3-3:04.0=0.3秒のはず: {h2['time_diff_sec']}"
    )
    print(f"parse_race_result_html: {len(horses)}頭を正しくパース(ラップ分析行の混入なしを確認)")
    print(f"  1着: {h1}")
    print(f"  2着差: {h2['time_diff_sec']}秒")

    # fetch_race_ids_for_date: 実ネットワーク無しでdb.netkeiba.com形式の一覧ページをモック
    MOCK_DAY_LIST_HTML = """
    <html><body>
    <a href="/race/202508030911/">11R テスト賞</a>
    <a href="/race/202508030910/">10R 前座レース</a>
    <a href="/race/202508030910/">10R 前座レース(重複リンク)</a>
    <a href="/race/202535010111/">地方競馬レース(JRAではないので除外されるはず)</a>
    </body></html>
    """
    race_ids = fetch_race_ids_for_date("2025-10-26", fetch_fn=lambda url: MOCK_DAY_LIST_HTML)
    assert race_ids == ["202508030910", "202508030911"], (
        f"地方競馬(basho code 35)は除外され、JRAの2件だけが重複除去・ソート済みで残るはず: {race_ids}"
    )
    print(f"fetch_race_ids_for_date: 地方競馬を除外し、重複除去・ソート済みで{race_ids}を取得")

    # grade抽出: 障害重賞(J.G1)は平地重賞と区別し、未重賞(Gマーク無し)はNoneになるはず
    jump_meta = parse_race_metadata(
        '<html><head><title>中山大障害(J.G1) 結果・払戻 | 2025年12月21日 中山12R'
        'レース情報(JRA) - netkeiba</title></head><body></body></html>'
    )
    assert jump_meta["grade"] == "JG1", jump_meta
    ungraded_meta = parse_race_metadata(
        '<html><head><title>3歳未勝利 結果・払戻 | 2025年1月5日 中山1R'
        'レース情報(JRA) - netkeiba</title></head><body></body></html>'
    )
    assert ungraded_meta["grade"] is None, ungraded_meta
    print("parse_race_metadata: 障害重賞(J.G1)と平地重賞(G1)を区別、未重賞はNoneになることを確認")

    assert generate_weekend_dates("2025-10-20", "2025-10-26") == ["2025-10-25", "2025-10-26"], (
        "2025-10-20(月)〜10-26(日)の範囲なら土日は10/25・10/26の2日のはず"
    )
    print("generate_weekend_dates: 期間内の土日のみを正しく列挙")

    # backfill: day_list取得→race結果取得の2段階が正しくキャッシュ・再開されるか確認
    def mock_fetch(url: str) -> str:
        if "db.netkeiba.com/race/list" in url:
            return MOCK_DAY_LIST_HTML
        return MOCK_RESULT_HTML

    with tempfile.TemporaryDirectory() as tmp:
        race_cache_path = Path(tmp) / "races.json"
        day_cache_path = Path(tmp) / "days.json"

        # 1回目: request_budget=1だと、day_list取得(1回)で予算を使い切り、race結果はまだ0件のはず
        r1 = backfill("2025-10-20", "2025-10-26", request_budget=1,
                      race_cache_path=race_cache_path, day_cache_path=day_cache_path, fetch_fn=mock_fetch)
        assert r1["requests_used"] == 1 and r1["fetched_races"] == 0, r1
        assert r1["day_cache_size"] == 1, "1日分のday_listだけキャッシュされているはず"
        print(f"backfill(budget=1、1回目): {r1}")

        # 2回目: 十分な予算を与えると、day_listは再取得せず(キャッシュ済み)、race結果を取得するはず
        r2 = backfill("2025-10-20", "2025-10-26", request_budget=10,
                      race_cache_path=race_cache_path, day_cache_path=day_cache_path, fetch_fn=mock_fetch)
        assert r2["fetched_races"] == 2, f"2つのrace_id(202508030910, 911)が新規取得されるはず: {r2}"
        print(f"backfill(budget=10、2回目、day_list再取得なしのはず): {r2}")

        # 3回目: 全部キャッシュ済みなので新規取得は0件のはず(再開可能性)
        r3 = backfill("2025-10-20", "2025-10-26", request_budget=10,
                      race_cache_path=race_cache_path, day_cache_path=day_cache_path, fetch_fn=mock_fetch)
        assert r3["requests_used"] == 0 and r3["fetched_races"] == 0, (
            f"全件キャッシュ済みのはずなのに新規リクエストが発生している: {r3}"
        )
        print(f"backfill(3回目、全件キャッシュ済み): {r3}（再取得0件を確認）")

        # cache_to_feature_rows: build_features.pyのbuild_feature_matrixにそのまま渡せるか確認
        final_race_cache = load_json_cache(race_cache_path)
        feature_rows = cache_to_feature_rows(final_race_cache)
        assert len(feature_rows) == 4, f"2レース×2頭=4行のはず: {len(feature_rows)}"
        sys.path.insert(0, os.path.dirname(__file__))
        from build_features import build_feature_matrix  # noqa: E402
        matrix = build_feature_matrix(feature_rows, min_jockey_rides=1)
        assert len(matrix) == 4
        print(f"cache_to_feature_rows → build_feature_matrix: {len(matrix)}行、連携成功")

    print("fetch_historical_results.py 自己テストすべてOK(実HTML構造に基づくモック、実ネットワーク未使用)")
