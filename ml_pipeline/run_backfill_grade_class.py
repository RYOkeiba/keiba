#!/usr/bin/env python3
"""run-backfill-grade-class: backfill_grade_class.backfill_grade_class()を
コマンドラインから実行する(2023/2025キャッシュのgrade/class_level欠損補完、持ち主依頼)。

day_race_index.jsonに記録済みの全日付(2023〜2025年、約313日)を対象に、
db.netkeiba.com/race/list/{date}/ を再取得してgrade/class_levelのみ補完する。
個別レース結果ページは再取得しない(README記載の設計方針、ネットワーク負荷最小化)。

使い方:
    python3 run_backfill_grade_class.py
"""
from __future__ import annotations

import sys
import time

from backfill_grade_class import backfill_grade_class
from fetch_historical_results import DAY_INDEX_CACHE_PATH, load_json_cache


def main() -> None:
    day_index = load_json_cache(DAY_INDEX_CACHE_PATH)
    dates = sorted(day_index.keys())
    print(f"対象日数: {len(dates)}日（{dates[0] if dates else '-'} 〜 {dates[-1] if dates else '-'}）",
          file=sys.stderr)

    t0 = time.monotonic()
    result = backfill_grade_class(dates)
    elapsed = time.monotonic() - t0

    print(f"完了: {result}", file=sys.stderr)
    print(f"所要時間: {elapsed:.0f}秒（{elapsed/60:.1f}分）", file=sys.stderr)


if __name__ == "__main__":
    main()
