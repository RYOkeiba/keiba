#!/usr/bin/env python3
"""Discordへ通知を送る。秘密はコードに書かず環境変数 KEIBA_DISCORD_WEBHOOK から取得する。"""
import os
import sys
import json
import urllib.request
from datetime import datetime
from pathlib import Path


def log_notify_result(content: str, status: int) -> None:
    """hooks/enforce_procedure.py がStopチェックに使う送信ログ。
    data/.discord_log.jsonl に1行JSONで追記する（git管理対象外、実行履歴のみ）。
    """
    log_path = Path(__file__).resolve().parent.parent / "data" / ".discord_log.jsonl"
    entry = {
        "status": status,
        "content_head": content[:80],
        "timestamp": datetime.now().isoformat(timespec="seconds"),
    }
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def notify(content: str) -> int:
    webhook = os.environ.get("KEIBA_DISCORD_WEBHOOK")
    if not webhook:
        print("KEIBA_DISCORD_WEBHOOK is not set", file=sys.stderr)
        return 1
    data = json.dumps({"content": content}).encode("utf-8")
    req = urllib.request.Request(
        webhook,
        data=data,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "keiba-cycle-bot/1.0",
        },
    )
    with urllib.request.urlopen(req) as resp:
        status = resp.status
    log_notify_result(content, status)
    return status


if __name__ == "__main__":
    message = sys.argv[1] if len(sys.argv) > 1 else "テスト通知"
    status = notify(message)
    print(f"status={status}")
