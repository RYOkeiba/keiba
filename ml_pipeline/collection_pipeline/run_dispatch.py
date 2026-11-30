#!/usr/bin/env python3
"""run-dispatch: GitHub Actions等のcronから呼ぶCLIエントリポイント。

⚠️ 現状の制約(2026-11-29): discovery(対象レースの発見・DB登録)とPhase1〜3の実際の
netkeiba/JRAアクセス関数は未実装(dispatcher.pyのdocstring参照、実HTML検証が必要)。
そのため現時点では「登録済みレースが無い→何もしない」という安全な空振り状態になる。
実装が完了するまで、このワークフローを有効化しても実際のデータ収集は行われない
(エラーにはならないが、収集も進まない)。
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db  # noqa: E402
import dispatcher  # noqa: E402


def main() -> None:
    conn = db.connect()
    active_before = db.get_active_races(conn)
    print(f"[run_dispatch] アクティブなレース数: {len(active_before)}")

    summary = dispatcher.run_dispatch_cycle(conn, datetime.now())

    print(f"[run_dispatch] 処理済みフェーズ: {len(summary['processed'])}件")
    print(f"[run_dispatch] 完了(final_status=ok): {summary['finalized_ok']}")
    print(f"[run_dispatch] 安全スキップ(SKIPPED_STALE): {summary['skipped_stale']}")
    if summary["errors"]:
        print(f"[run_dispatch] エラー: {summary['errors']}")

    conn.close()


if __name__ == "__main__":
    main()
