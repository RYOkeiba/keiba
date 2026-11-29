#!/usr/bin/env python3
"""fetch-historical-results: 大規模過去データ取得の枠組み(骨組み)。

設計方針(ユーザー依頼セクション2「莫大な過去データの学習とスケーリング方針」):
- scripts/fetch_netkeiba.py の取得関数(レート制限2秒込み)をそのまま再利用する
  (このリポジトリで既に動作確認済みの基盤を再発明しない)。
- パース対象のCSSセレクタ(tr.HorseList, td.Result_Num 等)は
  scripts/backtest_kikuka_fetch_cache.py で実際に動作確認済みのものをそのまま使う
  (未検証のセレクタを当て推量で書かない)。
- 取得結果は race_id をキーにJSONキャッシュへ**再開可能(resumable)**な形で保存する。
  既にキャッシュ済みのrace_idは再取得しない(netkeibaへの負荷軽減、
  methodology/collection_spec.mdの「負荷配慮」原則と同じ)。
- race_idの一覧は呼び出し側が明示的に渡す(本モジュールはrace_idを推測・生成しない。
  存在するかどうか確認できないURL/IDを当て推量で叩くことはしない)。

⚠️ 現状の制約(ml_pipeline/README.md参照): このファイルは骨組みであり、
実際の数万〜数十万件規模のバックフィルはこのセッションでは実行していない。
自己テストはネットワークアクセスを行わず、fetch関数を注入(dependency injection)した
モック入力で、キャッシュ・再開・パースのロジックのみを検証する。
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from fetch_netkeiba import fetch as netkeiba_fetch  # noqa: E402

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

DEFAULT_CACHE_PATH = Path(__file__).resolve().parent / ".cache" / "historical_races.json"


def parse_race_result_html(html: str) -> list[dict]:
    """race.netkeiba.com/race/result.html の確定結果ページをパースする。
    セレクタはscripts/backtest_kikuka_fetch_cache.pyのfield_with_odds()で
    動作確認済みのものと同一(tr.HorseList / td.Result_Num / td.Horse_Info a / Odds列)。
    現状はrank・horse_id・horse_name・ninki・oddsのみを取る(それ以外の列は
    実HTMLでの列位置を未検証のため、当て推量で追加しない。必要になったら
    実際のページで確認してから拡張すること)。
    """
    if BeautifulSoup is None:
        raise RuntimeError("bs4が必要です")
    soup = BeautifulSoup(html, "html.parser")
    horses = []
    for row in soup.select("tr.HorseList"):
        rank_td = row.find("td", class_="Result_Num")
        name_a = row.select_one("td.Horse_Info a")
        odds_tds = row.find_all("td", class_=lambda c: c and "Odds" in c)
        ninki_td = next((t for t in odds_tds if "Txt_C" in t.get("class", [])), None)
        odds_td = next((t for t in odds_tds if "Txt_R" in t.get("class", [])), None)
        if not (rank_td and name_a and ninki_td and odds_td):
            continue
        m = re.search(r"/horse/(\w+)", name_a.get("href", ""))
        rank_text = rank_td.get_text(strip=True)
        horses.append({
            "finish_position": int(rank_text) if rank_text.isdigit() else None,
            "horse_name": name_a.get_text(strip=True),
            "horse_id": m.group(1) if m else None,
            "popularity": int(ninki_td.get_text(strip=True)),
            "odds": float(odds_td.get_text(strip=True)),
        })
    return horses


def load_cache(cache_path: Path = DEFAULT_CACHE_PATH) -> dict:
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    return {}


def save_cache(cache: dict, cache_path: Path = DEFAULT_CACHE_PATH) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def bulk_fetch_race_results(
    race_ids: list[str],
    race_date_by_id: dict[str, str],
    cache_path: Path = DEFAULT_CACHE_PATH,
    limit: int | None = None,
    fetch_fn=netkeiba_fetch,
) -> dict:
    """race_idのリストを受け取り、キャッシュに無いものだけ取得する(再開可能)。
    race_date_by_id: {race_id: "YYYY-MM-DD"} を必須で渡す
    (特徴量生成(build_features.py)のリーク防止チェックに日付が必須なため、
    取得時点で日付を記録しておく)。
    limit: 1回の呼び出しで新規取得する件数の上限(netkeibaへの負荷を小分けにするため。
    Noneなら全件、ただしrace_ids件数が多い場合は呼び出し側で明示的にlimitを指定すること)。
    fetch_fn: 本番ではnetkeiba_fetchを使うが、自己テストではモックを注入できる。
    """
    cache = load_cache(cache_path)
    fetched, failed, skipped = 0, [], 0
    for race_id in race_ids:
        if race_id in cache:
            skipped += 1
            continue
        if limit is not None and fetched >= limit:
            break
        try:
            html = fetch_fn(f"https://race.netkeiba.com/race/result.html?race_id={race_id}")
            horses = parse_race_result_html(html)
            cache[race_id] = {
                "race_id": race_id,
                "race_date": race_date_by_id[race_id],
                "horses": horses,
            }
            fetched += 1
        except Exception as e:  # noqa: BLE001 — 1件の失敗で全体を止めない(大規模バックフィル前提)
            failed.append({"race_id": race_id, "error": str(e)})
    save_cache(cache, cache_path)
    return {"fetched": fetched, "skipped_cached": skipped, "failed": failed, "cache_size": len(cache)}


if __name__ == "__main__":
    import tempfile

    # 自己テスト: 実ネットワークを使わず、モックHTMLでパース・キャッシュ・再開の
    # ロジックのみを検証する(実HTMLでの検証はこのセッションでは別途・小規模に行う)。
    MOCK_HTML = """
    <table>
      <tr class="HorseList">
        <td class="Result_Num">1</td>
        <td class="Horse_Info"><a href="/horse/2019104567/">テストホース</a></td>
        <td class="Odds Txt_C">2</td>
        <td class="Odds Txt_R">3.4</td>
      </tr>
      <tr class="HorseList">
        <td class="Result_Num">2</td>
        <td class="Horse_Info"><a href="/horse/2018109876/">テストホース2</a></td>
        <td class="Odds Txt_C">1</td>
        <td class="Odds Txt_R">1.8</td>
      </tr>
    </table>
    """

    if BeautifulSoup is None:
        print("bs4が無いため自己テストをスキップします", file=sys.stderr)
        sys.exit(0)

    parsed = parse_race_result_html(MOCK_HTML)
    assert len(parsed) == 2
    assert parsed[0]["finish_position"] == 1 and parsed[0]["horse_id"] == "2019104567"
    assert parsed[1]["odds"] == 1.8 and parsed[1]["popularity"] == 1
    print(f"parse_race_result_html: モックHTMLから{len(parsed)}頭分を正しくパース")

    call_log = []

    def mock_fetch(url: str) -> str:
        call_log.append(url)
        return MOCK_HTML

    with tempfile.TemporaryDirectory() as tmp:
        cache_path = Path(tmp) / "cache.json"
        race_ids = ["202501010101", "202501010102", "202501010103"]
        dates = {rid: "2025-01-01" for rid in race_ids}

        # 1回目: 全件未キャッシュなので3件取得されるはず
        result1 = bulk_fetch_race_results(race_ids, dates, cache_path=cache_path, fetch_fn=mock_fetch)
        assert result1["fetched"] == 3 and result1["skipped_cached"] == 0
        assert len(call_log) == 3
        print(f"bulk_fetch_race_results(1回目): {result1}")

        # 2回目: 全件キャッシュ済みなので再取得(=mock_fetch呼び出し)が発生しないはず(再開可能性)
        result2 = bulk_fetch_race_results(race_ids, dates, cache_path=cache_path, fetch_fn=mock_fetch)
        assert result2["fetched"] == 0 and result2["skipped_cached"] == 3
        assert len(call_log) == 3, "キャッシュ済みレースを再取得してはいけない(netkeibaへの負荷軽減)"
        print(f"bulk_fetch_race_results(2回目、再開): {result2}（再取得0件を確認）")

        # limit指定: 新規race_idを追加しても、limitで取得件数を小分けにできるか確認
        more_ids = race_ids + ["202501010104", "202501010105"]
        more_dates = {**dates, "202501010104": "2025-01-01", "202501010105": "2025-01-01"}
        result3 = bulk_fetch_race_results(
            more_ids, more_dates, cache_path=cache_path, limit=1, fetch_fn=mock_fetch
        )
        assert result3["fetched"] == 1, "limit=1なら新規取得は1件だけのはず"
        print(f"bulk_fetch_race_results(limit=1、小分け実行): {result3}")

        # キャッシュ内容にrace_dateが保存されているか(build_features.pyのリーク監査に必須)
        final_cache = load_cache(cache_path)
        assert final_cache["202501010101"]["race_date"] == "2025-01-01"
        print("キャッシュにrace_dateが保存されていることを確認(リーク監査の前提)")

    print("fetch_historical_results.py 自己テストすべてOK(モックHTML・実ネットワーク未使用)")
