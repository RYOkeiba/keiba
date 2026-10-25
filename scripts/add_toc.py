#!/usr/bin/env python3
"""Markdownファイルの## 見出しからGitHub形式の目次を生成し、先頭(タイトル直後)に挿入する。
効率化のため手作業でアンカーを作らず、ここで機械的に生成する。

使い方: add_toc.py <file.md> [file2.md ...]
"""
import re
import sys


def github_anchor(heading: str) -> str:
    """GitHubのMarkdownアンカー生成規則(簡易版): 小文字化、空白->ハイフン、
    英数字・ひらがな/カタカナ/漢字・ハイフン・アンダースコア以外を除去。"""
    s = heading.strip().lower()
    s = re.sub(r"[^\w぀-ヿ一-鿿\- ]", "", s)
    s = s.replace(" ", "-")
    return s


def add_toc(path: str):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    lines = text.split("\n")
    if any(l.strip() == "## 目次" for l in lines):
        print(f"skip(既に目次あり): {path}")
        return
    headings = [l[3:].strip() for l in lines if l.startswith("## ")]
    if not headings:
        print(f"skip(## 見出しなし): {path}")
        return
    toc_lines = ["## 目次"] + [f"{i+1}. [{h}](#{github_anchor(h)})" for i, h in enumerate(headings)]
    toc_block = "\n".join(toc_lines) + "\n"

    # 最初の "# タイトル" の直後に挿入
    for i, l in enumerate(lines):
        if l.startswith("# "):
            insert_at = i + 1
            # タイトル直後の空行はスキップ
            while insert_at < len(lines) and lines[insert_at].strip() == "":
                insert_at += 1
            new_lines = lines[:insert_at] + ["", toc_block.rstrip("\n")] + lines[insert_at:]
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(new_lines))
            print(f"OK: {path}（見出し{len(headings)}件）")
            return
    print(f"skip(# タイトルなし): {path}")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        add_toc(p)
