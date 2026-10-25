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
import random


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


def _race_level_net(bets: list[dict]) -> dict[str, int]:
    """race_idごとに純損益(payout-stake合計)を集計する。"""
    net: dict[str, int] = {}
    for b in bets:
        net[b["race_id"]] = net.get(b["race_id"], 0) + (b["payout"] - b["stake"])
    return net


def paired_net_diffs(ai_bets: list[dict], favorite_bets: list[dict]) -> list[int]:
    """AI台帳と1番人気台帳の両方に存在するrace_idについて、
    (AI純損益 - 1番人気純損益)のリストを円単位で返す（レース単位でペアリング）。"""
    ai_net = _race_level_net(ai_bets)
    fav_net = _race_level_net(favorite_bets)
    common = sorted(set(ai_net) & set(fav_net))
    return [ai_net[r] - fav_net[r] for r in common]


def paired_diff_confidence_interval(
    ai_bets: list[dict], favorite_bets: list[dict], resamples: int = 2000, seed: int = 0
) -> dict:
    """「AI回収率が1番人気単勝を、信頼区間を考慮しても上回るか」
    (methodology/verification_design.mdの3区分判定の根拠)を定量化する。
    レース単位の純損益差をブートストラップ再標本化し、平均差の95%信頼区間(円)を返す。
    以前はbaseline_comparison()が点推定の差しか出しておらず、最終判定に必要な
    不確実性の評価ができなかった（2026-10-25、外部監査3回目で指摘、追加）。
    n<2では統計的に意味のある区間を作れないため、reliable=Falseで明示する。
    """
    diffs = paired_net_diffs(ai_bets, favorite_bets)
    n = len(diffs)
    if n == 0:
        return {"n": 0, "mean_diff": 0.0, "ci_low": None, "ci_high": None, "reliable": False}
    mean_diff = sum(diffs) / n
    if n < 2:
        return {"n": n, "mean_diff": mean_diff, "ci_low": None, "ci_high": None, "reliable": False}
    rng = random.Random(seed)
    means = []
    for _ in range(resamples):
        sample = [rng.choice(diffs) for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    lo = means[max(0, int(0.025 * resamples))]
    hi = means[min(resamples - 1, int(0.975 * resamples))]
    return {"n": n, "mean_diff": mean_diff, "ci_low": lo, "ci_high": hi, "reliable": True}


def determine_tier(n_races: int, ci_low: float | None, ci_high: float | None,
                    min_races_final: int = 20) -> str:
    """methodology/verification_design.mdの3区分を機械的に決定する。
    n_races: 結果の出た対象レース数（累計）。ci_low/ci_high: paired_diff_confidence_intervalの出力。
    """
    if n_races < min_races_final or ci_low is None or ci_high is None:
        return "判断保留"
    if ci_low > 0:
        return "優位性を支持する証拠が得られた"
    if ci_high <= 0:
        return "優位性を支持する証拠が得られなかった"
    return "判断保留"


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

    # paired_diff_confidence_interval / determine_tier の自己テスト
    ai_sample = [
        {"race_id": f"r{i}", "stake": 100, "payout": 300} for i in range(25)
    ]  # 全勝、常にAIが有利
    fav_sample = [
        {"race_id": f"r{i}", "stake": 100, "payout": 0} for i in range(25)
    ]  # 全敗
    pd = paired_diff_confidence_interval(ai_sample, fav_sample)
    print(f"ペア差分95%信頼区間(円): {pd['ci_low']:.0f} - {pd['ci_high']:.0f}（n={pd['n']}）")
    assert pd["reliable"] is True
    assert pd["ci_low"] > 0, "AIが常に+200円、favoriteが常に-100円の差なら下限もプラスのはず"
    tier = determine_tier(25, pd["ci_low"], pd["ci_high"])
    assert tier == "優位性を支持する証拠が得られた", f"想定外のtier: {tier}"
    print(f"3区分判定: {tier}")

    tier_few = determine_tier(5, pd["ci_low"], pd["ci_high"])
    assert tier_few == "判断保留", "20レース未満は常に判断保留のはず"

    pd_n1 = paired_diff_confidence_interval(ai_sample[:1], fav_sample[:1])
    assert pd_n1["reliable"] is False, "n=1では信頼区間は計算不可のはず"
    print("paired_diff_confidence_interval/determine_tier 自己テストOK")

    print("自己テストすべてOK")
