#!/usr/bin/env python3
"""Discordへ通知を送る。秘密はコードに書かず環境変数 KEIBA_DISCORD_WEBHOOK から取得する。"""
import os
import sys
import json
import urllib.request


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
        return resp.status


if __name__ == "__main__":
    message = sys.argv[1] if len(sys.argv) > 1 else "テスト通知"
    status = notify(message)
    print(f"status={status}")
