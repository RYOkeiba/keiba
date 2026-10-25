#!/usr/bin/env python3
"""菊花賞バックテスト: 期待値(EV)ベースの選定ロジックを検証する。

キャッシュ(data/backtest/kikuka_cache.json)を使うため、netkeibaへの再アクセスはしない。

確率モデル: 前走3走の着順から簡易スコアを作り(1/着順の合計)、上位10人気内で正規化して
「自分の推定確率」とする。これをbet_value_analysis.pyでオッズと突き合わせ、
EVが最大の馬（プラスなら）に賭ける。全馬マイナスEVなら見送り(投資0)。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bet_value_analysis import expected_value  # noqa: E402
from probability_model import market_implied_probabilities  # noqa: E402
from compute_backtest_stats import roi, wilson_score_interval, max_drawdown  # noqa: E402

SHRINKAGE = 0.7  # 市場確率への縮小度合い(0=完全に自前スコア、1=完全に市場通り)
# 反省(2026-10-25): 自前スコアを上位10頭"内だけ"で正規化すると、大穴に不当な確率を
# 割り振ってしまい、見せかけのプラスEVを量産した。市場の確率を基準(prior)にして、
# そこからの乖離だけを反映する設計に修正。

CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "backtest" / "kikuka_cache.json"
STAKE = 5000


def recent_form_score(last3: list) -> float:
    score = 0.0
    for race in last3:
        try:
            rank = int(race["rank"])
            score += 1.0 / rank
        except (ValueError, KeyError):
            continue
    return score


def my_probabilities(horses: list) -> dict:
    """市場内包確率(prior)に、前走フォームスコアの正規化値を少しだけ混ぜる(shrinkage)。
    市場の判断を基準にし、形勢で微調整するだけにとどめる(大穴への過剰な確率付与を防ぐ)。"""
    odds_by_name = {h["name"]: h["odds"] for h in horses}
    market = market_implied_probabilities(odds_by_name)

    scores = {h["name"]: recent_form_score(h.get("last3", [])) for h in horses}
    total_score = sum(scores.values())
    n = len(horses)
    form_prob = ({name: s / total_score for name, s in scores.items()} if total_score > 0
                 else {name: 1.0 / n for name in scores})

    blended = {name: SHRINKAGE * market[name] + (1 - SHRINKAGE) * form_prob[name]
               for name in market}
    # 正規化(合計1に)
    total = sum(blended.values())
    return {name: p / total for name, p in blended.items()}


def analyze_year(year_data: dict) -> dict:
    horses = year_data["field_topN"]
    probs = my_probabilities(horses)
    evs = []
    for h in horses:
        p = probs[h["name"]]
        ev = expected_value(p, h["odds"])
        evs.append({**h, "my_prob": p, "ev": ev})
    evs.sort(key=lambda x: -x["ev"])
    best = evs[0]
    if best["ev"] <= 0:
        return {"pick": None, "reason": "全馬マイナスEV、見送り", "payout": 0, "stake": 0}
    won = (best["rank"] == "1")
    payout = int(best["odds"] * STAKE) if won else 0
    return {
        "pick": best["name"], "ev": best["ev"], "odds": best["odds"],
        "result_rank": best["rank"], "won": won, "payout": payout, "stake": STAKE,
    }


if __name__ == "__main__":
    if not CACHE_PATH.exists():
        print(f"キャッシュが無い: {CACHE_PATH}。先にbacktest_kikuka_fetch_cache.pyを実行", file=sys.stderr)
        sys.exit(1)
    cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))

    bets = []
    skipped = 0
    for year in sorted(cache.keys(), key=int):
        r = analyze_year(cache[year])
        if r["pick"] is None:
            print(f"{year}: {r['reason']}")
            skipped += 1
            continue
        print(f"{year}: {r['pick']}(EV{r['ev']:+.1%}, オッズ{r['odds']}) → "
              f"{r['result_rank']}着 {'的中' if r['won'] else '不的中'} 払戻{r['payout']}円")
        bets.append({"race_id": year, "stake": r["stake"], "payout": r["payout"]})

    print(f"\n=== 集計(賭けた年={len(bets)}、見送り={skipped}) ===")
    if bets:
        print(f"EVルールでの回収率: {roi(bets):.1%}")
        wins = sum(1 for b in bets if b["payout"] > 0)
        lo, hi = wilson_score_interval(wins, len(bets))
        print(f"的中率: {wins}/{len(bets)} = {wins/len(bets):.1%} (95%CI {lo:.1%}-{hi:.1%})")
        print(f"最大ドローダウン: {max_drawdown(bets)}円")
    print("比較: 1番人気単勝ベースライン(19年) = 104.2% / 型1単独ルール(19年) = 89.5%")
