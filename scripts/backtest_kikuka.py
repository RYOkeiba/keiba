#!/usr/bin/env python3
"""菊花賞の過去レースで「1番人気単勝に賭け続けた場合」のベースライン回収率を計算する。

data/backtest/README.mdの段階1(結果+1番人気払戻のベースライン)に対応。
各年のrace_idはresult.htmlの「過去のレース結果」内movie.htmlリンクから取得済み
(data/backtest/kikuka_winners.mdの元データ)。

使い方: backtest_kikuka.py
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_netkeiba import fetch  # noqa: E402
from compute_backtest_stats import roi, wilson_score_interval, max_drawdown  # noqa: E402

try:
    from bs4 import BeautifulSoup
except ImportError:
    print("bs4が必要です", file=sys.stderr)
    sys.exit(1)

STAKE = 5000  # 1レースあたりの仮想投資額(ALL.md方針と統一)

RACE_IDS_BY_YEAR = {
    2025: "202508030911", 2024: "202408050611", 2023: "202308020711",
    2022: "202209040711", 2021: "202109040611", 2020: "202008040611",
    2019: "201908040711", 2018: "201808040711", 2017: "201708040711",
    2016: "201608040711", 2015: "201508040711", 2014: "201408040711",
    2013: "201308040711", 2012: "201208040711", 2011: "201108050611",
    2010: "201008050611", 2009: "200908040611", 2008: "200808040611",
    2007: "200708040711", 2006: "200608050611",
}


def analyze_year(race_id: str) -> dict:
    html = fetch(f"https://race.netkeiba.com/race/result.html?race_id={race_id}")
    if "HorseList" not in html:
        raise ValueError("ページが旧形式(race.netkeiba.comの現行テンプレート非対応)。"
                          "db.netkeiba.com側での取得が必要（未実装）")
    soup = BeautifulSoup(html, "html.parser")

    # 1番人気の単勝オッズを本結果テーブルから探す(着順に関わらず人気列で特定)
    favorite_odds = None
    favorite_result = None
    for row in soup.select("tr.HorseList"):
        cells = row.find_all("td")
        if len(cells) < 10:
            continue
        rank_td = row.find("td", class_="Result_Num")
        ninki_td = row.find("td", class_=re.compile(r"\bOdds\b.*BgYellow|\bBgYellow\b.*Odds"))
        odds_td = row.find("td", class_=re.compile(r"\bOdds\b.*Txt_R"))
        if ninki_td and ninki_td.get_text(strip=True) == "1":
            favorite_odds = float(odds_td.get_text(strip=True)) if odds_td else None
            favorite_result = rank_td.get_text(strip=True) if rank_td else None

    # 単勝払戻テーブルから、勝ち馬の人気を確認(クロスチェック)
    payout_table = soup.find("table", class_="Payout_Detail_Table")
    winner_ninki = None
    tansho_payout = None
    if payout_table:
        text = payout_table.get_text(" ", strip=True)
        m = re.search(r"単勝\s+\d+\s+([\d,]+)円\s+(\d+)人気", text)
        if m:
            tansho_payout = int(m.group(1).replace(",", ""))
            winner_ninki = int(m.group(2))

    favorite_won = (winner_ninki == 1)
    payout = tansho_payout * (STAKE // 100) if favorite_won and tansho_payout else 0

    return {
        "favorite_odds": favorite_odds,
        "favorite_result": favorite_result,
        "winner_ninki": winner_ninki,
        "favorite_won": favorite_won,
        "stake": STAKE,
        "payout": payout,
    }


if __name__ == "__main__":
    bets = []
    failed_years = []
    print(f"{'年':<6}{'1番人気着順':<10}{'1番人気オッズ':<12}{'1番人気勝利':<10}{'払戻':<10}")
    for year in sorted(RACE_IDS_BY_YEAR.keys(), reverse=True):
        rid = RACE_IDS_BY_YEAR[year]
        try:
            r = analyze_year(rid)
        except Exception as e:
            print(f"{year}: 取得失敗 {type(e).__name__} {e}", file=sys.stderr)
            failed_years.append(year)
            continue
        bets.append({"race_id": f"kikuka{year}", "stake": r["stake"], "payout": r["payout"]})
        print(f"{year:<6}{(r['favorite_result'] or '?'):<10}{str(r['favorite_odds']):<12}"
              f"{str(r['favorite_won']):<10}{r['payout']}円")

    print(f"\n=== 集計(n={len(bets)}年、取得失敗: {failed_years}) ===")
    print(f"回収率: {roi(bets):.1%}")
    wins = sum(1 for b in bets if b['payout'] > 0)
    lo, hi = wilson_score_interval(wins, len(bets))
    print(f"1番人気の勝率: {wins}/{len(bets)} = {wins/len(bets):.1%} (95%信頼区間 {lo:.1%}-{hi:.1%})")
    print(f"最大ドローダウン: {max_drawdown(bets)}円")
