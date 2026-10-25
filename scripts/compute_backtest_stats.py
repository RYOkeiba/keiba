#!/usr/bin/env python3
"""prediction-backtest: 回収率・最大ドローダウン・信頼区間・確率校正をPython側で固定集計する。

設計方針(methodology/verification_design.md): 数値はここが唯一の正。
Claudeはこの出力を元に解釈・説明するだけで、暗算や印象で回収率を語らない。

入力の想定形式（1件=1レースの1買い目）:
    {"race_id": str, "stake": int, "payout": int, "predicted_prob": float|None}
    payout=0は外れ。predicted_probは確率校正に使う(無ければ校正はスキップ)。
"""
from __future__ import annotations

import math


def roi(bets: list[dict]) -> float:
    """回収率 = 払戻合計 / 投資合計。1.0が損益分岐点。"""
    stake_sum = sum(b["stake"] for b in bets)
    payout_sum = sum(b["payout"] for b in bets)
    return payout_sum / stake_sum if stake_sum else 0.0


def roi_excluding_max_payout(bets: list[dict]) -> float:
    """最大payoutの1件を除いた回収率。一発の大穴に依存していないかの頑健性チェック。"""
    if not bets:
        return 0.0
    max_idx = max(range(len(bets)), key=lambda i: bets[i]["payout"])
    rest = bets[:max_idx] + bets[max_idx + 1:]
    return roi(rest)


def wilson_score_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """勝率の95%信頼区間(デフォルトz=1.96)。サンプル数が少ないと区間が広くなる
    ＝「回収率が高く見えてもサンプル不足で信用できない」ことを数値で示す。"""
    if n == 0:
        return (0.0, 0.0)
    p = successes / n
    denom = 1 + z**2 / n
    center = (p + z**2 / (2 * n)) / denom
    margin = (z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2))) / denom
    return (max(0.0, center - margin), min(1.0, center + margin))


def max_drawdown(bets_in_order: list[dict]) -> int:
    """時系列順の賭けリストから、累積損益の最大ドローダウン（最大下落幅）を円で返す。"""
    cum = 0
    peak = 0
    max_dd = 0
    for b in bets_in_order:
        cum += b["payout"] - b["stake"]
        peak = max(peak, cum)
        max_dd = min(max_dd, cum - peak)
    return max_dd  # 負の値（例: -3000円なら最大3000円の落ち込み）


def baseline_comparison(ai_bets: list[dict], favorite_bets: list[dict]) -> dict:
    """AIの回収率と「1番人気単勝に機械的に賭け続けた場合」の回収率を比較する。"""
    return {
        "ai_roi": roi(ai_bets),
        "favorite_roi": roi(favorite_bets),
        "diff": roi(ai_bets) - roi(favorite_bets),
    }


def calibration_bins(predictions: list[dict], n_bins: int = 5) -> list[dict]:
    """確率校正: predicted_probを帯（0-20%,20-40%...）に分け、各帯の実際の勝率と比較する。
    predictions: [{"predicted_prob": float(0-1), "won": bool}, ...]
    """
    bins = [[] for _ in range(n_bins)]
    for p in predictions:
        prob = p["predicted_prob"]
        idx = min(int(prob * n_bins), n_bins - 1)
        bins[idx].append(p["won"])
    result = []
    for i, b in enumerate(bins):
        lo, hi = i / n_bins, (i + 1) / n_bins
        actual_rate = sum(b) / len(b) if b else None
        result.append({
            "predicted_range": f"{lo:.0%}-{hi:.0%}",
            "n": len(b),
            "actual_win_rate": actual_rate,
        })
    return result


if __name__ == "__main__":
    # 自己テスト: 既知の入力で各関数の出力が妥当か確認
    sample_bets = [
        {"race_id": "r1", "stake": 100, "payout": 0},
        {"race_id": "r2", "stake": 100, "payout": 500},
        {"race_id": "r3", "stake": 100, "payout": 0},
        {"race_id": "r4", "stake": 100, "payout": 150},
    ]
    r = roi(sample_bets)
    assert abs(r - 1.625) < 1e-9, f"roi計算が誤り: {r}"
    print(f"回収率: {r:.1%}（期待値162.5%と一致）")

    r_ex = roi_excluding_max_payout(sample_bets)
    print(f"最大払戻除外後の回収率: {r_ex:.1%}（期待は大きく下がる）")
    assert r_ex < r, "最大払戻を除くと回収率は下がるはず"

    lo, hi = wilson_score_interval(2, 4)
    print(f"4戦2勝の信頼区間: {lo:.1%} - {hi:.1%}（サンプル少なく区間は広いはず）")
    assert hi - lo > 0.3, "サンプル数4なら信頼区間は広いはず"

    dd = max_drawdown(sample_bets)
    print(f"最大ドローダウン: {dd}円")
    assert dd <= 0, "ドローダウンは0以下のはず"

    cal = calibration_bins([
        {"predicted_prob": 0.3, "won": True},
        {"predicted_prob": 0.3, "won": False},
        {"predicted_prob": 0.3, "won": False},
        {"predicted_prob": 0.7, "won": True},
    ])
    print("確率校正ビン:", cal)

    print("自己テストすべてOK")
