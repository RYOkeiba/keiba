#!/usr/bin/env python3
"""race-probability-model: オッズからの市場内包確率（de-vig）計算。

設計方針(methodology/verification_design.md): 確率計算はPython側に固定する。
Claudeの判断（◎○▲△や定性的な見解）とは独立に、客観的・再現可能な基準値を提供する。

手法: 単勝オッズの逆数を正規化する比例法（proportional method）。
控除率（JRAは単勝約20%）を除いた「市場が織り込んでいる勝率」を逆算する。
※本来はShin's method等でフェイバリット・ロングショットバイアスを補正すべきだが、
まずは透明で検証しやすい比例法から始める（次の改善候補として明記）。
"""
from __future__ import annotations


def market_implied_probabilities(odds_by_umaban: dict[str, float]) -> dict[str, float]:
    """単勝オッズの辞書 {馬番: オッズ} から、控除率を除いた勝率を返す。

    例: {"1": 2.4, "2": 5.3, ...} -> {"1": 0.38, "2": 0.17, ...}（合計が1になるよう正規化）
    """
    raw = {uma: 1.0 / odds for uma, odds in odds_by_umaban.items() if odds and odds > 0}
    total = sum(raw.values())
    if total == 0:
        return {uma: 0.0 for uma in odds_by_umaban}
    return {uma: v / total for uma, v in raw.items()}


def overround(odds_by_umaban: dict[str, float]) -> float:
    """控除率（オッズの逆数の合計 - 1）。JRA単勝は理論上約0.20（20%）。"""
    raw_sum = sum(1.0 / odds for odds in odds_by_umaban.values() if odds and odds > 0)
    return raw_sum - 1.0


if __name__ == "__main__":
    # 自己テスト: 既知のオッズで合計が1になるか、控除率が妥当な範囲(0.1-0.3程度)か確認
    sample = {"1": 2.4, "2": 5.3, "3": 6.2, "4": 6.9, "5": 8.4, "6": 14.3,
              "7": 47.0, "8": 44.2, "9": 59.0, "10": 53.7, "11": 19.3, "12": 41.6}
    probs = market_implied_probabilities(sample)
    total = sum(probs.values())
    ov = overround(sample)
    print(f"合計確率: {total:.4f}（1.0になるはず）")
    print(f"控除率: {ov:.1%}（JRA単勝は理論上約20%前後のはず）")
    for uma, p in sorted(probs.items(), key=lambda x: -x[1])[:3]:
        print(f"  馬番{uma}: 市場内包勝率 {p:.1%}（オッズ{sample[uma]}倍）")
    assert abs(total - 1.0) < 1e-9, "確率の合計が1になっていない"
    print("自己テストOK")
