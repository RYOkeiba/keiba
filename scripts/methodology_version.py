#!/usr/bin/env python3
"""予想時点のmethodology（collection_spec.md・prediction_prompt.md）のgit状態を
特定するための小さなユーティリティ。

問題: prediction.mdに「手法バージョン: methodology/prediction_prompt.md」とだけ
書いても、同ファイルは改訂されるため後からどの改訂時点かが特定できない
（2026-10-25の外部監査で指摘）。gitのコミットハッシュを記録することで、
`git show {hash}:methodology/prediction_prompt.md` で当時の内容を再現できるようにする。

使い方:
    python3 scripts/methodology_version.py
    → 現在のcollection_spec.md・prediction_prompt.mdの最新コミットハッシュを表示
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TARGET_FILES = ["methodology/collection_spec.md", "methodology/prediction_prompt.md"]


def current_version() -> dict[str, str]:
    """各ファイルの最新コミットハッシュ(短縮)を返す。コミットされていない変更が
    あれば"+dirty"を付与する。"""
    result = {}
    for f in TARGET_FILES:
        try:
            h = subprocess.run(
                ["git", "log", "-1", "--format=%h", "--", f],
                cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=10,
            ).stdout.strip()
        except Exception:
            h = "unknown"
        if not h:
            h = "uncommitted"
        # git diff --quiet だけだとステージ済み(git add済み)だが未コミットの変更を
        # 見逃す（workdir vs index の差分しか見ないため）。--cachedでindex vs HEADも
        # 確認する（2026-10-25、外部監査3回目で指摘、修正）。
        unstaged = subprocess.run(
            ["git", "diff", "--quiet", "--", f], cwd=PROJECT_ROOT, timeout=10
        ).returncode
        staged = subprocess.run(
            ["git", "diff", "--cached", "--quiet", "--", f], cwd=PROJECT_ROOT, timeout=10
        ).returncode
        if unstaged != 0 or staged != 0:
            h += "+dirty"
        result[f] = h
    return result


def version_label() -> str:
    """prediction.md / bets_ledger.jsonlに書き込む1行ラベル。
    例: collection_spec@a1b2c3d, prediction_prompt@e4f5g6h
    """
    v = current_version()
    short = {Path(f).stem: h for f, h in v.items()}
    return ", ".join(f"{k}@{h}" for k, h in short.items())


if __name__ == "__main__":
    label = version_label()
    print(label)
    if "dirty" in label or "unknown" in label or "uncommitted" in label:
        print("注意: コミットされていない変更があります。予想前にコミットすることを推奨します。", file=sys.stderr)
