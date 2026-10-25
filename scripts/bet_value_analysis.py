#!/usr/bin/env python3
"""bet-value-analysis: 推定確率と実際のオッズを比較し、期待値・購入可否を計算する。

設計方針(methodology/verification_design.md): 「勝ちそうな馬」と「購入価値がある馬」は別。
期待値(EV)がプラスの馬だけが本来「買う価値がある」。印（◎○▲△）は能力評価の順位であって、
期待値の順位とは限らない——この区別をPython側で明示的に計算する。

⚠️ 警告(2026-10-25、菊花賞19年バックテストで実証、data/backtest/kikuka_ev_lesson.md参照):
EVが最大の馬を機械的に選ぶ(argmax)のは危険。推定確率の情報量が少ないと、
「本当に割安な馬」ではなく「自分の推定誤差が一番大きい馬」を選んでしまう
(ウィナーズカース)。実際に19年分のバックテストで的中率5.3%・大穴ばかり選ぶ
という結果になった。使う際は、十分なサンプル・根拠がある確率推定のときのみ
argmaxを使い、そうでなければ複数候補を比較するか、乖離に下駄を履かせない。
"""
from __future__ import annotations

from probability_model import market_implied_probabilities


def expected_value(win_prob: float, odds: float) -> float:
    """単勝の期待値。100円賭けたときの期待払戻 - 100円、を比率で返す。
    例: 0.1(10円) なら「100円賭けて平均110円戻る」、-0.1なら平均90円しか戻らない。
    """
    return win_prob * odds - 1.0


def analyze_race(odds_by_umaban: dict[str, float],
                  claude_prob_by_umaban: dict[str, float] | None = None) -> list[dict]:
    """各馬のEVを計算して返す。claude_prob_by_umabanが無ければ市場内包確率をそのまま使う
    （その場合EVは理論上ほぼ0に近くなる＝「市場通りなら妙味なし」の確認用）。
    """
    market_probs = market_implied_probabilities(odds_by_umaban)
    probs = claude_prob_by_umaban if claude_prob_by_umaban else market_probs
    rows = []
    for uma, odds in odds_by_umaban.items():
        p = probs.get(uma, 0.0)
        mp = market_probs.get(uma, 0.0)
        rows.append({
            "umaban": uma,
            "odds": odds,
            "market_prob": mp,
            "used_prob": p,
            "ev": expected_value(p, odds),
            "breakeven_prob": 1.0 / odds if odds else None,
            "positive_ev": expected_value(p, odds) > 0,
        })
    return sorted(rows, key=lambda r: -r["ev"])


if __name__ == "__main__":
    # 自己テスト: 市場内包確率そのものを使った場合、EVはどの馬もほぼ0(控除率分マイナス)になるはず
    sample_odds = {"1": 2.4, "2": 5.3, "3": 6.2, "8": 1.7}
    rows = analyze_race(sample_odds)
    for r in rows:
        print(f"馬番{r['umaban']}: odds={r['odds']} market_prob={r['market_prob']:.1%} "
              f"EV={r['ev']:+.1%} positive_ev={r['positive_ev']}")
    # 市場確率そのまま使うとEVは全馬マイナス(控除率分)のはず
    assert all(r["ev"] < 0 for r in rows), "市場確率そのまま使った場合、EVは全馬マイナスのはず"
    print("自己テストOK（市場確率のみではEVは全馬マイナス＝妙味なしを正しく検出）")

    # Claudeの推定確率が市場と乖離している場合の例（妙味ありのケース）
    claude_prob = {"1": 0.45, "2": 0.15, "3": 0.10, "8": 0.30}  # 合計1.0
    rows2 = analyze_race(sample_odds, claude_prob)
    print("\n--- Claude推定確率を使った場合 ---")
    for r in rows2:
        print(f"馬番{r['umaban']}: odds={r['odds']} used_prob={r['used_prob']:.1%} "
              f"EV={r['ev']:+.1%} positive_ev={r['positive_ev']}")
