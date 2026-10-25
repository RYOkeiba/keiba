#!/usr/bin/env python3
"""菊花賞バックテスト用データをまとめて取得し、JSONキャッシュに保存する。

効率化のため、一度取得したら以後の分析(型1単独、期待値ベース等)は
このキャッシュを再利用する。netkeibaへの再アクセスをしない。

出力: data/backtest/kikuka_cache.json
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_netkeiba import fetch  # noqa: E402

try:
    from bs4 import BeautifulSoup
except ImportError:
    print("bs4が必要です", file=sys.stderr)
    sys.exit(1)

TOP_N = 10
CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "backtest" / "kikuka_cache.json"

RACE_IDS = {
    2025: "202508030911", 2024: "202408050611", 2023: "202308020711",
    2022: "202209040711", 2021: "202109040611", 2020: "202008040611",
    2019: "201908040711", 2018: "201808040711", 2017: "201708040711",
    2016: "201608040711", 2015: "201508040711", 2014: "201408040711",
    2013: "201308040711", 2012: "201208040711", 2011: "201108050611",
    2010: "201008050611", 2009: "200908040611", 2008: "200808040611",
    2007: "200708040711",
}


def field_with_odds(race_id: str) -> list[dict]:
    html = fetch(f"https://race.netkeiba.com/race/result.html?race_id={race_id}")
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
        m = re.search(r"/horse/(\d+)", name_a.get("href", ""))
        horses.append({
            "rank": rank_td.get_text(strip=True),
            "name": name_a.get_text(strip=True),
            "horse_id": m.group(1) if m else None,
            "ninki": int(ninki_td.get_text(strip=True)),
            "odds": float(odds_td.get_text(strip=True)),
        })
    return horses


def last3(horse_id: str) -> list:
    html = fetch(f"https://db.netkeiba.com/horse/result/{horse_id}/")
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", class_="db_h_race_results")
    if not table:
        return []
    rows = table.find_all("tr")
    past = []
    for r in rows[2:5]:
        cells = [td.get_text(strip=True) for td in r.find_all(["th", "td"])]
        if len(cells) < 20:
            continue
        past.append({
            "race_name": cells[4], "rank": cells[11], "distance": cells[14],
            "margin": cells[19],
        })
    return past


if __name__ == "__main__":
    cache = {}
    for year, rid in sorted(RACE_IDS.items()):
        print(f"取得中: {year}年...", file=sys.stderr)
        try:
            field = field_with_odds(rid)
        except Exception as e:
            print(f"{year}: 出馬表取得失敗 {e}", file=sys.stderr)
            continue
        topN = sorted([h for h in field if h["ninki"] <= TOP_N], key=lambda h: h["ninki"])
        for h in topN:
            if h["horse_id"]:
                h["last3"] = last3(h["horse_id"])
            else:
                h["last3"] = []
        cache[str(year)] = {"race_id": rid, "field_topN": topN}

    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"保存しました: {CACHE_PATH} ({len(cache)}年分)")
