#!/usr/bin/env python3
"""PreToolUseフック: Write/Edit/Bashの内容にwebhook URL・APIキー等の秘密パターンが
含まれていたらブロックする。過去にwebhook値が会話に露出した実例の再発防止。

Claude Code PreToolUse hook契約: stdinにJSON({tool_name, tool_input, ...})を受け取り、
ブロックする場合はexit code 2 + stderrメッセージ（Claudeに差し戻される）。
"""
import json
import re
import sys

SECRET_PATTERNS = [
    (r"discord\.com/api/webhooks/\d+/[\w-]+", "Discord webhook URL"),
    (r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}", "APIキー/パスワードらしき文字列"),
]


def extract_text(tool_input: dict) -> str:
    parts = []
    for key in ("content", "command", "new_string", "file_text"):
        v = tool_input.get(key)
        if isinstance(v, str):
            parts.append(v)
    return "\n".join(parts)


def main():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0  # 読めなければ素通し（安全側だが壊さない）

    tool_input = payload.get("tool_input", {}) or {}
    text = extract_text(tool_input)
    if not text:
        return 0

    for pattern, label in SECRET_PATTERNS:
        m = re.search(pattern, text)
        if m:
            print(f"ブロック: {label}が検出されました（該当箇所: {m.group(0)[:50]}...）。"
                  f"秘密値は書かない・表示しない（CLAUDE.md絶対のルール）。", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
