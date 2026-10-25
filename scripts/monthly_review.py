#!/usr/bin/env python3
"""月次振り返り: data/stats/bets_ledger.jsonl（実レースのみ）を集計し、
compute_backtest_stats.pyの関数で回収率・ドローダウン・信頼区間を算出して
data/stats/monthly/{YYYY-MM}.md に書き出す。

設計方針(methodology/verification_design.md): 数値はPythonコードの出力が唯一の正。
サンプル数が少ない月は「判断不可」と明記する（過大な結論を出さない）。

使い方:
    python3 scripts/monthly_review.py            # 今月分を集計
    python3 scripts/monthly_review.py 2026-10    # 指定月を集計
    python3 scripts/monthly_review.py --selftest # 自己テストのみ（ファイル出力なし）
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compute_backtest_stats import (  # noqa: E402
    baseline_comparison,
    max_drawdown,
    roi,
    roi_excluding_max_payout,
    wilson_score_interval,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LEDGER_PATH = PROJECT_ROOT / "data" / "stats" / "bets_ledger.jsonl"
FAVORITE_LEDGER_PATH = PROJECT_ROOT / "data" / "stats" / "favorite_ledger.jsonl"
MONTHLY_DIR = PROJECT_ROOT / "data" / "stats" / "monthly"
# methodology/v1_2026-10.md（固定・変更不可）:
# 「合格条件: AI回収率 > 毎レース1番人気単勝の回収率、かつ結果の出たレースが20以上」
MIN_RACES_TO_REVISE = 10  # methodology/README.mdの改訂ルール（手法を改訂してよい最低条件）
MIN_RACES_FINAL_JUDGEMENT = 20  # v1_2026-10.mdの最終合否判定基準（固定・変更不可）


def load_ledger(path: Path) -> list[dict]:
    if not path.exists():
        return []
    bets = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        bets.append(json.loads(line))
    return bets


def bets_for_month(bets: list[dict], yyyy_mm: str) -> list[dict]:
    return sorted(
        (b for b in bets if b.get("date", "").startswith(yyyy_mm)),
        key=lambda b: b.get("date", ""),
    )


def build_report(yyyy_mm: str, bets: list[dict], favorite_bets: list[dict] | None = None) -> str:
    favorite_bets = favorite_bets or []
    races = sorted({b["race_id"] for b in bets})
    lines = [f"# {yyyy_mm} 月次振り返り（累積ではなく単月、中間報告）", "",
              f"- 対象レース数（今月・累積ではない）: {len(races)}", f"- 買い目件数: {len(bets)}"]

    if not bets:
        lines.append("- 対象なし（この月は実レースの記録がありません）")
        return "\n".join(lines) + "\n"

    total_roi = roi(bets)
    dd = max_drawdown(bets)

    # 信頼区間はレース単位で計算する（買い目単位ではない）。
    # 1レースに複数買い目（例: 菊花賞の単勝+馬連2点）があっても、同一レースの結果は
    # 独立した試行ではないため、買い目件数をnにすると標本数を実際より多く見せてしまう
    # （2026-10-25の外部監査で指摘、実バグとして確認・修正）。
    # レース単位の成否は「そのレースの払戻合計が投資合計を上回ったか」で判定する。
    race_success = {}
    for b in bets:
        race_success.setdefault(b["race_id"], {"stake": 0, "payout": 0})
        race_success[b["race_id"]]["stake"] += b["stake"]
        race_success[b["race_id"]]["payout"] += b["payout"]
    race_successes = sum(1 for v in race_success.values() if v["payout"] > v["stake"])
    lo, hi = wilson_score_interval(race_successes, len(races))

    lines.append(f"- AI回収率: {total_roi:.1%}")
    lines.append(f"- 的中件数/買い目件数: {sum(1 for b in bets if b['payout'] > 0)}/{len(bets)}"
                  "（参考値、買い目単位）")
    lines.append(f"- レース単位の成功率95%信頼区間: {lo:.1%} - {hi:.1%}"
                  f"（n=レース数{len(races)}、「払戻>投資」のレースを成功と判定）")
    lines.append(f"- 最大ドローダウン: {dd}円")
    if len(bets) >= 2:
        lines.append(f"- 最大払戻1件除外後の回収率: {roi_excluding_max_payout(bets):.1%}（頑健性チェック）")

    if favorite_bets:
        cmp = baseline_comparison(bets, favorite_bets)
        lines.append(f"- 1番人気単勝の回収率（同一レース・同額のベースライン）: {cmp['favorite_roi']:.1%}")
        lines.append(f"- AI回収率 - 1番人気単勝回収率: {cmp['diff']:+.1%}")
    else:
        lines.append("- ⚠️ ベースライン(1番人気単勝)の記録が無いため比較できません"
                      "（data/stats/favorite_ledger.jsonlへの記録漏れ）")

    lines.append("")
    # methodology/v1_2026-10.md（固定・変更不可）: 最終合否判定は結果20レース以上が条件。
    # 10レースは「手法を改訂してよい」ための別の最低条件（methodology/README.md）であり、
    # 最終判定の基準ではない（2026-10-25の外部監査で、この2つの基準の混同を指摘・修正）。
    if len(races) < MIN_RACES_TO_REVISE:
        lines.append(
            f"**判断不可**: 対象レース数が{len(races)}件（手法改訂の最低条件{MIN_RACES_TO_REVISE}件未満）。"
            "この月単独の回収率・信頼区間から手法の良否を判断しない。"
        )
    elif len(races) < MIN_RACES_FINAL_JUDGEMENT:
        lines.append(
            f"**中間段階（判断保留）**: 対象レース数が{len(races)}件。手法改訂の検討は可能だが、"
            f"最終的な合否判定の基準（v1_2026-10.md: 結果{MIN_RACES_FINAL_JUDGEMENT}レース以上）には未達。"
            "上記の数値は参考情報であり、優位性の有無を結論づけない。"
        )
    else:
        lines.append(
            f"対象レース数が最終判定基準の{MIN_RACES_FINAL_JUDGEMENT}件以上に達している。"
            "ただし信頼区間が広い場合は依然「判断保留」とすべき"
            "（methodology/verification_design.mdの3区分: 支持/保留/不支持）。"
            "最終的な合否は判定日(2027-04-30)に行う。"
        )

    lines.append("")
    lines.append("## 対象レース一覧")
    for rid in races:
        names = {b["race_name"] for b in bets if b["race_id"] == rid}
        lines.append(f"- {rid}: {', '.join(sorted(names))}")

    return "\n".join(lines) + "\n"


def run_selftest() -> None:
    sample = [
        {"race_id": "r1", "race_name": "テストA", "date": "2099-01-05", "stake": 1000, "payout": 0},
        {"race_id": "r2", "race_name": "テストB", "date": "2099-01-10", "stake": 1000, "payout": 2500},
    ]
    favorite_sample = [
        {"race_id": "r1", "race_name": "テストA", "date": "2099-01-05", "stake": 1000, "payout": 1800},
        {"race_id": "r2", "race_name": "テストB", "date": "2099-01-10", "stake": 1000, "payout": 0},
    ]
    report = build_report("2099-01", sample, favorite_sample)
    assert "対象レース数（今月・累積ではない）: 2" in report
    assert "AI回収率: 125.0%" in report
    assert "1番人気単勝の回収率" in report
    assert "判断不可" in report  # 2件 < MIN_RACES_TO_REVISE(10)

    # 15件のユニークなrace_idを作り、MIN_RACES_TO_REVISE(10) <= races < MIN_RACES_FINAL_JUDGEMENT(20) を狙う
    mid_sample = [dict(b, race_id=f"{b['race_id']}_{i}") for i, b in enumerate((sample * 8)[:15])]
    mid_report = build_report("2099-02", mid_sample)
    assert "中間段階（判断保留）" in mid_report  # 10件 <= races < 20件

    empty_report = build_report("2099-03", bets_for_month(sample, "2099-03"))
    assert "対象なし" in empty_report
    print("自己テストすべてOK")
    print(report)


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        run_selftest()
        return

    yyyy_mm = sys.argv[1] if len(sys.argv) > 1 else date.today().strftime("%Y-%m")
    bets = load_ledger(LEDGER_PATH)
    favorite_bets = load_ledger(FAVORITE_LEDGER_PATH)
    month_bets = bets_for_month(bets, yyyy_mm)
    month_favorite_bets = bets_for_month(favorite_bets, yyyy_mm)
    report = build_report(yyyy_mm, month_bets, month_favorite_bets)

    MONTHLY_DIR.mkdir(parents=True, exist_ok=True)
    out_path = MONTHLY_DIR / f"{yyyy_mm}.md"
    out_path.write_text(report, encoding="utf-8")
    print(report)
    print(f"書き出し: {out_path}")


if __name__ == "__main__":
    main()
