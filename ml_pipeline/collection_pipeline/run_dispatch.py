#!/usr/bin/env python3
"""run-dispatch: GitHub Actions等のcronから呼ぶCLIエントリポイント。

discovery(未来の対象レース発見、6時間間隔)→Phase1〜3のdispatchを1回で実行する
(dispatcher.run_full_cycle)。対象レースが未公開の間は何もせず空振りする(エラーにならない)。
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db  # noqa: E402
import config  # noqa: E402
import dispatcher  # noqa: E402


def main() -> None:
    conn = db.connect()
    active_before = db.get_active_races(conn)
    print(f"[run_dispatch] アクティブなレース数: {len(active_before)}")

    summary = dispatcher.run_full_cycle(conn, config.now_jst())
    d = summary["discovery"]
    print(f"[run_dispatch] discovery: 実行={d['ran']} 新規/更新登録={d['registered']} エラー={d['errors']}")

    print(f"[run_dispatch] 処理済みフェーズ: {len(summary['processed'])}件")
    print(f"[run_dispatch] 完了(final_status=ok): {summary['finalized_ok']}")
    print(f"[run_dispatch] 安全スキップ(SKIPPED_STALE): {summary['skipped_stale']}")
    if summary["errors"]:
        print(f"[run_dispatch] エラー: {summary['errors']}")

    conn.close()


if __name__ == "__main__":
    main()
