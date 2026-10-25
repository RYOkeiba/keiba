#!/usr/bin/env python3
"""db.netkeiba.comの騎手成績ページ(通算)をBeautifulSoupで正確にパースする。

列対応は実データで検証済み(2026-10-25、松山弘平 jockey_id=01126):
  1着+2着+3着+着外の合計 / 勝率 を逆算して総騎乗数と整合することを確認。

使い方: fetch_jockey_stats.py <jockey_id> [jockey_id2 ...]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_netkeiba import fetch  # noqa: E402

try:
    from bs4 import BeautifulSoup
except ImportError:
    print("bs4が必要です: pip install beautifulsoup4", file=sys.stderr)
    sys.exit(1)

COLUMNS = [
    "年度", "順位", "1着", "2着", "3着", "着外",
    "重賞_出走", "重賞_勝利", "特別_出走", "特別_勝利", "平場_出走", "平場_勝利",
    "芝_出走", "芝_勝利", "ダート_出走", "ダート_勝利",
    "勝率", "連対率", "複勝率", "収得賞金", "代表馬",
]


def fetch_career_total(jockey_id: str) -> dict:
    """騎手の通算成績(年度別テーブルの「通算」行)を取得する。"""
    url = f"https://db.netkeiba.com/jockey/result/{jockey_id}/"
    html = fetch(url)
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if table is None:
        raise ValueError(f"テーブルが見つかりません: {url}")
    name = soup.find("title").get_text(strip=True).split("|")[0].strip()
    for row in table.find_all("tr"):
        cells = [td.get_text(strip=True) for td in row.find_all(["th", "td"])]
        if cells and cells[0] == "通算" and len(cells) == len(COLUMNS):
            data = dict(zip(COLUMNS, cells))
            data["jockey_id"] = jockey_id
            data["name"] = name
            return data
    raise ValueError(f"通算行が見つかりません: {url}")


def turf_win_rate(data: dict) -> float:
    starts = int(data["芝_出走"].replace(",", ""))
    wins = int(data["芝_勝利"].replace(",", ""))
    return wins / starts if starts else 0.0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("使い方: fetch_jockey_stats.py <jockey_id> [jockey_id2 ...]", file=sys.stderr)
        sys.exit(1)
    for jid in sys.argv[1:]:
        try:
            d = fetch_career_total(jid)
            print(f"{d['name']}({jid}): 通算{d['1着']}勝 芝{d['芝_出走']}戦{d['芝_勝利']}勝"
                  f"(芝勝率{turf_win_rate(d):.1%}) 全体勝率{d['勝率']}")
        except Exception as e:
            print(f"{jid}: 取得失敗 {type(e).__name__} {e}", file=sys.stderr)
