#!/usr/bin/env python3
"""菊花賞バックテスト段階2: 上位5人気の前走3走成績を実際に取得し、
prediction_prompt.mdの型1(能力評価)に基づく簡易ルールで◎を選び、
「1番人気単勝ベースライン」(104.2%)と比較する。

型6(統計的優位性)は検証済み統計が無いため今回も使用しない(正直な制約)。
型1の具体的ルール: 上位5人気の中で、前走3走の最高着順(1着>2着>...)が
最も良い馬を◎とする。同着の場合はオッズが低い方を優先。
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_netkeiba import fetch  # noqa: E402
from compute_backtest_stats import roi  # noqa: E402

try:
    from bs4 import BeautifulSoup
except ImportError:
    print("bs4が必要です", file=sys.stderr)
    sys.exit(1)

STAKE = 5000
TOP_N = 10  # 対象を上位何人気まで広げるか(段階2パイロットの反省: 上位5では人気薄の優勝を拾えなかった)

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


def last3_best_rank(horse_id: str) -> tuple[int | None, list]:
    """前走3走の最高着順(数値、小さいほど良い)と、生データを返す。取れなければNone。"""
    html = fetch(f"https://db.netkeiba.com/horse/result/{horse_id}/")
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", class_="db_h_race_results")
    if not table:
        return None, []
    rows = table.find_all("tr")
    past = []
    # rows[1]が当該レース自身であることが多いため、rows[2:5]を前走3走とする
    for r in rows[2:5]:
        cells = [td.get_text(strip=True) for td in r.find_all(["th", "td"])]
        if len(cells) < 12:
            continue
        rank_str = cells[11]
        race_name = cells[4]
        past.append((rank_str, race_name))
    ranks = []
    for rank_str, _ in past:
        try:
            ranks.append(int(rank_str))
        except ValueError:
            continue
    best = min(ranks) if ranks else None
    return best, past


def analyze_year(year: int, race_id: str) -> dict:
    field = field_with_odds(race_id)
    topN = sorted([h for h in field if h["ninki"] <= TOP_N], key=lambda h: h["ninki"])

    candidates = []
    for h in topN:
        if not h["horse_id"]:
            continue
        best_rank, past = last3_best_rank(h["horse_id"])
        candidates.append({**h, "best_rank": best_rank, "past": past})

    # 型1ルール: 前走3走の最高着順が最も良い馬を◎。無ければ除外。同着はオッズ低い方。
    scored = [c for c in candidates if c["best_rank"] is not None]
    if not scored:
        return {"year": year, "pick": None, "error": "前走データ取得不可"}
    scored.sort(key=lambda c: (c["best_rank"], c["odds"]))
    pick = scored[0]

    won = (pick["rank"] == "1")
    # 実際の払戻は単勝オッズから概算(厳密な公式払戻ではなく概算、注記する)
    payout = int(pick["odds"] * STAKE) if won else 0

    return {
        "year": year, "pick": pick["name"], "pick_ninki": pick["ninki"],
        "pick_odds": pick["odds"], "pick_rank": pick["rank"],
        "pick_best_rank_last3": pick["best_rank"], "won": won, "payout": payout,
        "candidates": [(c["name"], c["ninki"], c["best_rank"]) for c in candidates],
    }


if __name__ == "__main__":
    bets = []
    for year, rid in sorted(RACE_IDS.items()):
        try:
            r = analyze_year(year, rid)
        except Exception as e:
            print(f"{year}: 失敗 {type(e).__name__} {e}", file=sys.stderr)
            continue
        print(f"\n=== {year}年 ===")
        if r.get("error"):
            print("エラー:", r["error"])
            continue
        print(f"候補(上位{TOP_N}人気の前走最高着順): {r['candidates']}")
        print(f"◎選定: {r['pick']}({r['pick_ninki']}人気,オッズ{r['pick_odds']},"
              f"前走最高{r['pick_best_rank_last3']}着) → 結果{r['pick_rank']}着 "
              f"{'的中' if r['won'] else '不的中'} 払戻(概算){r['payout']}円")
        bets.append({"race_id": f"kikuka{year}", "stake": STAKE, "payout": r["payout"]})

    if bets:
        print(f"\n=== 集計(n={len(bets)}年) ===")
        print(f"型1ルールでの回収率: {roi(bets):.1%}")
        print("比較: 1番人気単勝ベースライン(2007-2025,n=19) = 104.2%")
