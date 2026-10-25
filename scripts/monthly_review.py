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
    max_drawdown,
    roi,
    roi_excluding_max_payout,
    wilson_score_interval,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LEDGER_PATH = PROJECT_ROOT / "data" / "stats" / "bets_ledger.jsonl"
MONTHLY_DIR = PROJECT_ROOT / "data" / "stats" / "monthly"
MIN_RACES_FOR_JUDGEMENT = 10  # methodology/verification_design.mdの標準


def load_ledger() -> list[dict]:
    if not LEDGER_PATH.exists():
        return []
    bets = []
    for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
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


def build_report(yyyy_mm: str, bets: list[dict]) -> str:
    races = sorted({b["race_id"] for b in bets})
    lines = [f"# {yyyy_mm} 月次振り返り", "", f"- 対象レース数: {len(races)}", f"- 買い目件数: {len(bets)}"]

    if not bets:
        lines.append("- 対象なし（この月は実レースの記録がありません）")
        return "\n".join(lines) + "\n"

    total_roi = roi(bets)
    successes = sum(1 for b in bets if b["payout"] > 0)
    lo, hi = wilson_score_interval(successes, len(bets))
    dd = max_drawdown(bets)

    lines.append(f"- 回収率: {total_roi:.1%}")
    lines.append(f"- 的中件数/買い目件数: {successes}/{len(bets)}")
    lines.append(f"- 的中率95%信頼区間: {lo:.1%} - {hi:.1%}")
    lines.append(f"- 最大ドローダウン: {dd}円")
    if len(bets) >= 2:
        lines.append(f"- 最大払戻1件除外後の回収率: {roi_excluding_max_payout(bets):.1%}（頑健性チェック）")

    lines.append("")
    if len(races) < MIN_RACES_FOR_JUDGEMENT:
        lines.append(
            f"**判断不可**: 対象レース数が{len(races)}件（基準の{MIN_RACES_FOR_JUDGEMENT}件未満）のため、"
            "この月単独の回収率・信頼区間から手法の良否を判断しない"
            "（methodology/verification_design.mdのサンプル数ルール）。"
            "判定日(2027-04-30)までの累積で判断する。"
        )
    else:
        lines.append(
            f"対象レース数が{MIN_RACES_FOR_JUDGEMENT}件以上のため、上記の数値を参考情報として扱える。"
            "ただし最終判定は1番人気単勝との比較（判定日2027-04-30）で行う。"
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
    report = build_report("2099-01", sample)
    assert "対象レース数: 2" in report
    assert "回収率: 125.0%" in report
    assert "判断不可" in report  # 2件 < MIN_RACES_FOR_JUDGEMENT
    empty_report = build_report("2099-02", bets_for_month(sample, "2099-02"))
    assert "対象なし" in empty_report
    print("自己テストすべてOK")
    print(report)


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        run_selftest()
        return

    yyyy_mm = sys.argv[1] if len(sys.argv) > 1 else date.today().strftime("%Y-%m")
    bets = load_ledger()
    month_bets = bets_for_month(bets, yyyy_mm)
    report = build_report(yyyy_mm, month_bets)

    MONTHLY_DIR.mkdir(parents=True, exist_ok=True)
    out_path = MONTHLY_DIR / f"{yyyy_mm}.md"
    out_path.write_text(report, encoding="utf-8")
    print(report)
    print(f"書き出し: {out_path}")


if __name__ == "__main__":
    main()
