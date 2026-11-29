#!/usr/bin/env python3
"""run-backfill: fetch_historical_results.backfill()をコマンドラインから実行する。

長時間(最大数時間)のバックグラウンド実行を想定し、進捗をstderrへ定期的に出す。
途中で停止しても、backfill()側のインクリメンタル保存により、同じコマンドを
再実行すればキャッシュ済みの分はスキップして続きから再開する。

使い方:
    python3 run_backfill.py <start_date> <end_date> <request_budget>
例:
    python3 run_backfill.py 2025-01-01 2025-12-31 3500
"""
from __future__ import annotations

import sys
import time

from fetch_historical_results import (
    DAY_INDEX_CACHE_PATH,
    RACE_CACHE_PATH,
    backfill,
    generate_weekend_dates,
    load_json_cache,
)


def main() -> None:
    if len(sys.argv) != 4:
        print(f"使い方: {sys.argv[0]} <start_date> <end_date> <request_budget>", file=sys.stderr)
        sys.exit(1)
    start_date, end_date, request_budget = sys.argv[1], sys.argv[2], int(sys.argv[3])

    dates = generate_weekend_dates(start_date, end_date)
    print(f"対象期間: {start_date} 〜 {end_date}（土日 {len(dates)}日）、"
          f"リクエスト予算: {request_budget}", file=sys.stderr)

    before = load_json_cache(RACE_CACHE_PATH)
    print(f"開始時点のキャッシュ: race={len(before)}件、"
          f"day_index={len(load_json_cache(DAY_INDEX_CACHE_PATH))}日", file=sys.stderr)

    t0 = time.monotonic()
    result = backfill(start_date, end_date, request_budget)
    elapsed = time.monotonic() - t0

    print(f"完了: {result}", file=sys.stderr)
    print(f"所要時間: {elapsed:.0f}秒（{elapsed/60:.1f}分）", file=sys.stderr)
    if result["failed"]:
        print(f"失敗 {len(result['failed'])}件（最初の5件）: {result['failed'][:5]}", file=sys.stderr)


if __name__ == "__main__":
    main()
