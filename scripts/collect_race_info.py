#!/usr/bin/env python3
"""netkeibaからレース情報を収集する骨組みスクリプト。

運用ルール（handover/ALL.md §4）:
  - netkeibaへのアクセスは2秒以上間隔をあける
  - 取得したデータはdata/races/配下に保存する
"""
import time
import sys
from pathlib import Path

MIN_INTERVAL_SEC = 2.0


class RateLimiter:
    def __init__(self, min_interval: float = MIN_INTERVAL_SEC):
        self.min_interval = min_interval
        self._last = 0.0

    def wait(self):
        elapsed = time.monotonic() - self._last
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last = time.monotonic()


def save_raw(race_dir: Path, content: str):
    race_dir.mkdir(parents=True, exist_ok=True)
    (race_dir / "raw.md").write_text(content, encoding="utf-8")


if __name__ == "__main__":
    # 本番の実取得ロジックは競馬課長の移送コードと統合後に実装する。
    # ここでは骨組みのみ（レート制御・保存先の確認用）。
    print("骨組みスクリプト: 本番ロジックは移送後に統合します", file=sys.stderr)
    sys.exit(0)
