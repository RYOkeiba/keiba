#!/usr/bin/env python3
"""週末G3+レースの収集状況サマリー（具申書2026-10-25 ④の提案を反映）。

handover/upcoming_races.mdの重賞日程テーブルから、直近の週末（土日）の対象レースを
抜き出し、data/races/配下にcollection.md/prediction.mdが既にあるかを確認して
「未着手／収集済み／予想済み」をレポートする。数値を集計するわけではないので
compute_backtest_stats.pyは使わない（これは進捗チェックリスト、統計ではない）。

使い方:
    python3 scripts/weekly_collection_report.py           # 直近の土日を自動判定
    python3 scripts/weekly_collection_report.py --selftest
"""
from __future__ import annotations

import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from notify_discord import notify  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parent.parent
UPCOMING_PATH = PROJECT_ROOT / "handover" / "upcoming_races.md"
RACES_DIR = PROJECT_ROOT / "data" / "races"
WEEKLY_DIR = PROJECT_ROOT / "data" / "stats" / "weekly"

TABLE_ROW_RE = re.compile(
    r"^\|\s*(\d{1,2})/(\d{1,2})\([^)]+\)\s*\|\s*([^|]+?)\s*\|\s*(G[123])\s*\|\s*([^|]+?)\s*\|$"
)


def next_weekend(today: date) -> tuple[date, date]:
    """今日以降（今日含む）で最初の土曜日・日曜日を返す。"""
    days_to_sat = (5 - today.weekday()) % 7  # weekday(): 月=0...土=5,日=6
    sat = today + timedelta(days=days_to_sat)
    sun = sat + timedelta(days=1)
    return sat, sun


def resolve_year(month: int, day: int, today: date) -> int:
    """MM/DDに年を補う。今日より大きく過去に見える場合は来年とみなす。"""
    year = today.year
    candidate = date(year, month, day)
    if candidate < today - timedelta(days=180):
        return year + 1
    return year


def parse_target_races(today: date) -> list[dict]:
    if not UPCOMING_PATH.exists():
        return []
    races = []
    for line in UPCOMING_PATH.read_text(encoding="utf-8").splitlines():
        m = TABLE_ROW_RE.match(line.strip())
        if not m:
            continue
        month, day, name, grade, track = m.groups()
        month, day = int(month), int(day)
        year = resolve_year(month, day, today)
        try:
            race_date = date(year, month, day)
        except ValueError:
            continue
        races.append({"date": race_date, "name": name.strip(), "grade": grade, "track": track.strip()})
    return races


def collection_status(race_date: date, race_name: str) -> str:
    """data/races/配下に該当レースのcollection.md/prediction.mdがあるか確認する。"""
    prefix = race_date.isoformat()
    if not RACES_DIR.exists():
        return "未着手"
    for d in RACES_DIR.iterdir():
        if not d.is_dir() or not d.name.startswith(prefix):
            continue
        if race_name[:4] not in d.name:  # 名前の一部一致で緩く判定（表記ゆれに対応）
            continue
        if (d / "prediction.md").exists():
            return "予想済み"
        if (d / "collection.md").exists():
            return "収集済み（予想未）"
    return "未着手"


def build_report(today: date, races: list[dict]) -> str:
    sat, sun = next_weekend(today)
    lines = [f"# 週末収集状況サマリー（{today.isoformat()}作成、対象 {sat.isoformat()}〜{sun.isoformat()}）", ""]

    targets = [r for r in races if sat <= r["date"] <= sun]
    if not targets:
        lines.append("対象なし（handover/upcoming_races.mdにこの週末のレースが記載されていません）")
        return "\n".join(lines) + "\n"

    for r in sorted(targets, key=lambda x: x["date"]):
        status = collection_status(r["date"], r["name"])
        lines.append(f"- {r['date'].isoformat()} {r['name']}（{r['grade']}・{r['track']}）: **{status}**")

    not_started = [r for r in targets if collection_status(r["date"], r["name"]) == "未着手"]
    lines.append("")
    if not_started:
        lines.append(f"⚠️ 未着手 {len(not_started)}件あり。発走45分前までに収集を開始すること。")
    else:
        lines.append("全対象レースで収集または予想が進んでいます。")

    return "\n".join(lines) + "\n"


def run_selftest() -> None:
    today = date(2026, 10, 30)  # 金曜（次の土日=10/31,11/1）
    sat, sun = next_weekend(today)
    assert (sat, sun) == (date(2026, 10, 31), date(2026, 11, 1)), (sat, sun)

    races = [{"date": date(2026, 11, 1), "name": "天皇賞秋", "grade": "G1", "track": "東京"}]
    report = build_report(today, races)
    assert "天皇賞秋" in report
    assert "未着手" in report
    print(report)
    print("自己テストすべてOK")


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        run_selftest()
        return

    today = date.today()
    races = parse_target_races(today)
    report = build_report(today, races)

    WEEKLY_DIR.mkdir(parents=True, exist_ok=True)
    out_path = WEEKLY_DIR / f"{today.isoformat()}.md"
    out_path.write_text(report, encoding="utf-8")
    print(report)
    print(f"書き出し: {out_path}")

    try:
        status = notify(f"【週末収集状況サマリー】\n{report}")
        print(f"Discord通知 status={status}")
    except Exception as e:
        print(f"Discord通知失敗（KEIBA_DISCORD_WEBHOOK未設定等): {type(e).__name__} {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
