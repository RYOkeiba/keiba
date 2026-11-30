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


def _race_level_sums(bets: list[dict]) -> dict[str, tuple[int, int]]:
    """race_idごとに(投資合計, 払戻合計)を集計する。"""
    sums: dict[str, list[int]] = {}
    for b in bets:
        s = sums.setdefault(b["race_id"], [0, 0])
        s[0] += b["stake"]
        s[1] += b["payout"]
    return {rid: (s[0], s[1]) for rid, s in sums.items()}


def _roi_of_races(sums: dict[str, tuple[int, int]], race_ids: list[str]) -> float:
    stake_sum = sum(sums[r][0] for r in race_ids)
    payout_sum = sum(sums[r][1] for r in race_ids)
    return payout_sum / stake_sum if stake_sum else 0.0


def paired_diff_confidence_interval(
    ai_bets: list[dict], favorite_bets: list[dict], resamples: int = 2000, seed: int = 0
) -> dict:
    """「AI回収率が1番人気単勝を、信頼区間を考慮しても上回るか」
    (methodology/verification_design.mdの3区分判定の根拠、固定合格条件
    「AI回収率 > 1番人気単勝の回収率」methodology/v1_2026-10.md)を定量化する。

    重要: 固定合格条件は回収率（投資合計に対する払戻合計の比率）の比較であり、
    レースごとの純損益（円）の単純平均ではない。見送り（AI側stake:0）があると、
    円ベースの純損益差は「1番人気が負けたレース」を一方的にAI優位としてカウントして
    しまい、回収率ベースでは引き分け（双方0%）のケースでも「AI優位」という誤った
    信頼区間を出す（2026-10-25、外部監査4回目で具体的な反例とともに指摘、修正）。

    正しい実装: race_idでペアリングしたレース集合をブートストラップで再標本化し、
    毎回**AI回収率と1番人気回収率をそれぞれ比率として計算してから差を取る**
    （roi()と同じ定義: 払戻合計/投資合計）。これにより固定合格条件の指標と
    信頼区間の対象が一致する。
    n<2では統計的に意味のある区間を作れないため、reliable=Falseで明示する。
    """
    ai_sums = _race_level_sums(ai_bets)
    fav_sums = _race_level_sums(favorite_bets)
    common = sorted(set(ai_sums) & set(fav_sums))
    n = len(common)
    if n == 0:
        return {"n": 0, "mean_diff": 0.0, "ci_low": None, "ci_high": None, "reliable": False}

    point_diff = _roi_of_races(ai_sums, common) - _roi_of_races(fav_sums, common)
    if n < 2:
        return {"n": n, "mean_diff": point_diff, "ci_low": None, "ci_high": None, "reliable": False}

    rng = random.Random(seed)
    diffs = []
    for _ in range(resamples):
        sample = [rng.choice(common) for _ in range(n)]
        ai_roi_resampled = _roi_of_races(ai_sums, sample)
        fav_roi_resampled = _roi_of_races(fav_sums, sample)
        diffs.append(ai_roi_resampled - fav_roi_resampled)
    diffs.sort()
    lo = diffs[max(0, int(0.025 * resamples))]
    hi = diffs[min(resamples - 1, int(0.975 * resamples))]
    return {"n": n, "mean_diff": point_diff, "ci_low": lo, "ci_high": hi, "reliable": True}


def determine_tier(n_races: int, ci_low: float | None, ci_high: float | None,
                    min_races_final: int = 20) -> str:
    """methodology/verification_design.mdの3区分を機械的に決定する。
    n_races: **paired_diff_confidence_intervalが実際にペアリングできたレース数(n)**を渡すこと。
    AI台帳側のユニークレース数をそのまま渡すと、台帳不一致で信頼区間のサンプル数が
    実際には少ないのに最終判定基準を満たしたと誤判定しうる
    （2026-10-25、外部監査4回目で指摘、呼び出し側(monthly_review.py)を修正）。
    ci_low/ci_high: paired_diff_confidence_intervalの出力（回収率の差、比率）。
    """
    if n_races < min_races_final or ci_low is None or ci_high is None:
        return "判断保留"
    if ci_low > 0:
        return "優位性を支持する証拠が得られた"
    if ci_high <= 0:
        return "優位性を支持する証拠が得られなかった"
    return "判断保留"


def per_bet_returns(bets: list[dict]) -> list[float]:
    """1件ごとのリターン率 (payout-stake)/stake のリスト。stake=0(見送り)は対象外
    （ポートフォリオに含まれない賭けなのでブレ幅の計算に入れない）。"""
    return [(b["payout"] - b["stake"]) / b["stake"] for b in bets if b["stake"] > 0]


def sharpe_ratio(bets: list[dict], ddof: int = 1) -> dict:
    """シャープレシオ = リターン率の平均 / 標準偏差。回収率が同じでも、
    一発の大穴(outlier)に依存した高分散の戦略ほどシャープレシオは下がる
    （methodology/README.md外部依頼の設計思想、data/backtest/kikuka_ev_lesson.mdの
    教訓＝一発の的中で見かけ上の回収率が跳ねる問題への対策指標）。
    n<2は分散が定義できないためreliable=Falseで明示する（他の自己テスト関数と同じ方針）。
    """
    returns = per_bet_returns(bets)
    n = len(returns)
    if n < 2:
        return {
            "n": n,
            "mean_return": returns[0] if n == 1 else None,
            "std_return": None,
            "sharpe": None,
            "reliable": False,
        }
    mean = sum(returns) / n
    var = sum((r - mean) ** 2 for r in returns) / (n - ddof)
    std = var**0.5
    return {
        "n": n,
        "mean_return": mean,
        "std_return": std,
        "sharpe": (mean / std if std > 0 else None),
        "reliable": True,
    }


def calibration_bins(predictions: list[dict], n_bins: int = 5) -> list[dict]:
    """確率校正: predicted_probを帯（0-20%,20-40%...）に分け、各帯の実際の勝率と比較する。
    predictions: [{"predicted_prob": float(0-1), "won": bool}, ...]
    """
    bins = [[] for _ in range(n_bins)]
    for p in predictions:
        prob = p["predicted_prob"]
        idx = min(int(prob * n_bins), n_bins - 1)
        bins[idx].append(p)
    result = []
    for i, b in enumerate(bins):
        lo, hi = i / n_bins, (i + 1) / n_bins
        actual_rate = (sum(x["won"] for x in b) / len(b)) if b else None
        mean_pred = (sum(x["predicted_prob"] for x in b) / len(b)) if b else None
        result.append({
            "predicted_range": f"{lo:.0%}-{hi:.0%}",
            "n": len(b),
            "actual_win_rate": actual_rate,
            "mean_predicted_prob": mean_pred,
        })
    return result


def calibration_error(bins: list[dict]) -> float | None:
    """calibration_bins()の出力から、予測確率と実際の勝率の食い違いを1つの数値にする。
    各帯の|平均予測確率 - 実勝率|をサンプル数で重み付け平均する(帯ごとの件数が違うため、
    単純平均ではなく件数加重平均にする)。空の帯はNoneになるので除外する。
    データが無ければ(全帯が空)Noneを返す(0点ではなく「計算不可」として区別する、
    他の自己テスト関数と同じ方針)。小さいほど校正が良い(0が完全校正)。
    """
    weighted = [
        (b["n"], abs(b["mean_predicted_prob"] - b["actual_win_rate"]))
        for b in bins if b["n"] > 0 and b["actual_win_rate"] is not None
    ]
    total_n = sum(n for n, _ in weighted)
    if total_n == 0:
        return None
    return sum(n * e for n, e in weighted) / total_n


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

    # calibration_error: 帯ごとの|平均予測確率-実勝率|を件数加重平均した値を確認
    # 0.3の帯(n=3): |0.3 - 1/3| ≈ 0.0333、0.7の帯(n=1): |0.7 - 1.0| = 0.3
    # 加重平均 = (3*0.0333 + 1*0.3) / 4 = 0.1
    err = calibration_error(cal)
    assert err is not None and abs(err - 0.1) < 1e-6, f"calibration_errorの計算が誤り: {err}"
    print(f"calibration_error: {err:.4f}（0が完全校正、手計算の期待値0.1と一致）")

    empty_err = calibration_error(calibration_bins([]))
    assert empty_err is None, "予測データが無ければNone(計算不可)を返すべき"
    print("calibration_error(空データ): None（計算不可として区別、0と混同しない）")

    # paired_diff_confidence_interval / determine_tier の自己テスト
    ai_sample = [
        {"race_id": f"r{i}", "stake": 100, "payout": 300} for i in range(25)
    ]  # 全勝、常にAIが有利
    fav_sample = [
        {"race_id": f"r{i}", "stake": 100, "payout": 0} for i in range(25)
    ]  # 全敗
    pd = paired_diff_confidence_interval(ai_sample, fav_sample)
    print(f"ペア差分(回収率)95%信頼区間: {pd['ci_low']:+.1%} 〜 {pd['ci_high']:+.1%}（n={pd['n']}）")
    assert pd["reliable"] is True
    assert pd["ci_low"] > 0, "AIが常に300%回収、favoriteが常に0%なら下限もプラスのはず"
    tier = determine_tier(pd["n"], pd["ci_low"], pd["ci_high"])
    assert tier == "優位性を支持する証拠が得られた", f"想定外のtier: {tier}"
    print(f"3区分判定: {tier}")

    tier_few = determine_tier(5, pd["ci_low"], pd["ci_high"])
    assert tier_few == "判断保留", "20レース未満は常に判断保留のはず"

    # 回帰テスト(2026-10-25、外部監査4回目の反例): AIが全レース見送り(stake:0,payout:0)、
    # favoriteは毎回5,000円賭けて全敗。回収率は両者とも0%で引き分け（AI優位ではない）はず。
    # 円ベースの純損益差で判定していた旧実装は、これを「AI優位」と誤判定していた。
    miss_sample = [{"race_id": f"m{i}", "stake": 0, "payout": 0} for i in range(20)]
    fav_loss_sample = [{"race_id": f"m{i}", "stake": 5000, "payout": 0} for i in range(20)]
    assert roi(miss_sample) == 0.0 and roi(fav_loss_sample) == 0.0
    pd_miss = paired_diff_confidence_interval(miss_sample, fav_loss_sample)
    tier_miss = determine_tier(pd_miss["n"], pd_miss["ci_low"], pd_miss["ci_high"])
    assert tier_miss != "優位性を支持する証拠が得られた", (
        f"全見送りvs全敗(両者roi 0%)で「支持」と判定されるのは誤り: {pd_miss}"
    )
    print(f"回帰テスト(全見送りvs全敗): tier={tier_miss}（「支持」にならないことを確認）")

    pd_n1 = paired_diff_confidence_interval(ai_sample[:1], fav_sample[:1])
    assert pd_n1["reliable"] is False, "n=1では信頼区間は計算不可のはず"
    print("paired_diff_confidence_interval/determine_tier 自己テストOK")

    # sharpe_ratio 自己テスト: 回収率は同じでも分散が違う2戦略を比較
    # 戦略A: 105円⇔115円を繰り返す安定型(低分散・高シャープレシオが期待値)
    # (全件同額だと分散0でシャープレシオが未定義(None)になるため、わずかな分散を持たせる)
    steady = [{"race_id": f"s{i}", "stake": 100, "payout": 105 if i % 2 == 0 else 115}
              for i in range(10)]
    # 戦略B: 9回外して1回だけ大穴で的中、平均回収率は戦略Aと同じ110%だが分散が巨大
    jackpot = [{"race_id": f"j{i}", "stake": 100, "payout": 0} for i in range(9)]
    jackpot.append({"race_id": "j9", "stake": 100, "payout": 1100})
    sr_steady = sharpe_ratio(steady)
    sr_jackpot = sharpe_ratio(jackpot)
    assert abs(roi(steady) - roi(jackpot)) < 1e-9, "両戦略の回収率は同じになるよう設計したはず"
    assert sr_steady["reliable"] and sr_jackpot["reliable"]
    assert sr_steady["sharpe"] > sr_jackpot["sharpe"], (
        "回収率が同じでも、安定した戦略の方がシャープレシオは高いはず"
        f"(steady={sr_steady['sharpe']}, jackpot={sr_jackpot['sharpe']})"
    )
    print(f"シャープレシオ: 安定戦略={sr_steady['sharpe']:.2f} 大穴依存戦略={sr_jackpot['sharpe']:.2f}"
          f"（回収率は両方{roi(steady):.0%}で同じだが、安定戦略の方が高いはず）")

    sr_n1 = sharpe_ratio(steady[:1])
    assert sr_n1["reliable"] is False, "n=1では分散が定義できずreliable=Falseのはず"
    print("sharpe_ratio 自己テストOK")

    print("自己テストすべてOK")
