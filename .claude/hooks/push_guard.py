#!/usr/bin/env python3
"""git push の事前ガード（PreToolUse, matcher=Bash）。AI_HANDOVER.md「push運用ルール」の機械的強制。

ブロック条件（いずれかに当たればexit 2で止め、理由をClaudeへ返す）:
1. 強制push（--force / -f / --force-with-lease / +refspec）
2. main / master への push（直接pushは持ち主の個別承認が必要）
3. 追跡中の本番ディレクトリ（methodology/ data/races/ scripts/）に、push対象の未pushコミット差分がある
4. 承認が必要な例外に該当する差分:
   - テストの期待値・自己テストの改変（*_test*、自己テスト用 if __name__ ブロック内のassert変更は検出困難のため、
     テストファイル・ガードレール関数名を含む差分の検出に留める）
   - CI/ワークフロー（.github/）、Claude設定（.claude/）、ルール（CLAUDE.md）の変更
   - 既存の記録の削除・書き換え（PDCA_LOG.md・feedback_log.md・handover系の既存行の削除）
5. 秘密情報らしき文字列（Discord webhook・APIキー・トークン）を含む差分
6. ml_pipelineの自己テスト（race_db.py・export_monitor_data.py --selftest）が失敗する

チェックが通れば素通し（exit 0）。ガード自体の不具合で作業を止めないよう、gitが使えない等の
想定外エラーは安全側（ブロックせず警告のみ）に倒す。
"""
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
PRODUCTION_DIRS = ["methodology/", "data/races/", "scripts/"]
EXCEPTION_PATH_PATTERNS = [
    (re.compile(r"(^|/)tests?/|_test\.py$|test_.*\.py$"), "テストファイルの変更（期待値の書き換えの恐れ）"),
    (re.compile(r"^\.github/"), "CI/ワークフローの変更"),
    (re.compile(r"^\.claude/"), "Claude設定・hookの変更"),
    (re.compile(r"(^|/)CLAUDE\.md$"), "CLAUDE.md（リポジトリ全体ルール）の変更"),
]
# 持ち主承認（2026-12-02 案C）: .github/workflows/*.yml は、危険な構成を追加せず本番ディレクトリ差分が無い場合に限り承認なしで通す。
WORKFLOW_FILE = re.compile(r"^\.github/workflows/[\w.\-]+\.ya?ml$")
WORKFLOW_RISKY_ADDITIONS = [
    re.compile(r"secrets\."), re.compile(r"pull_request_target"), re.compile(r"contents:\s*write"),
    re.compile(r"(curl|wget)[^\n|]*\|\s*(ba)?sh"), re.compile(r"git\s+push"), re.compile(r"GITHUB_TOKEN\s*:\s*\$\{\{\s*secrets"),
    re.compile(r"actions:\s*write|packages:\s*write"),
]


def workflow_change_is_safe(path: str, base: str) -> bool:
    """追加行に危険な構成（secrets・pull_request_target・contents: write・curl|sh・git push 等）が無ければ True。"""
    patch = git("diff", f"{base}..HEAD", "--", path)
    added = [ln[1:] for ln in patch.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
    return not any(pat.search(line) for line in added for pat in WORKFLOW_RISKY_ADDITIONS)


PRE_EXISTING_RECORD_FILES = ["ml_pipeline/PDCA_LOG.md", "methodology/feedback_log.md"]
SECRET_PATTERNS = [
    re.compile(r"https://discord(app)?\.com/api/webhooks/\d+/[\w-]+"),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{30,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
]
SELFTEST_COMMANDS = [
    ["python3", "ml_pipeline/race_db.py"],
    ["python3", "ml_pipeline/export_monitor_data.py", "--selftest"],
]


def git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or f"git {' '.join(args)} failed")
    return out.stdout


def parse_push(command: str) -> tuple[list[str], list[str]]:
    """push コマンドの引数から (オプション, 位置引数) を取り出す。"""
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    idx = tokens.index("push") if "push" in tokens else len(tokens)
    rest = tokens[idx + 1:]
    opts = [t for t in rest if t.startswith("-")]
    args = [t for t in rest if not t.startswith("-")]
    return opts, args


def block(reason: str) -> int:
    print(f"[push_guard] push をブロックしました: {reason}", file=sys.stderr)
    print("持ち主の明示承認を得てから、対象を確認した上で実行してください。", file=sys.stderr)
    return 2


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    if payload.get("tool_name") != "Bash":
        return 0
    command = (payload.get("tool_input") or {}).get("command", "") or ""
    if not re.search(r"\bgit\s+push\b", command):
        return 0

    opts, args = parse_push(command)

    # 1. 強制push
    if any(o in ("--force", "-f", "--force-with-lease") or o.startswith("--force-with") for o in opts) \
            or any(a.startswith("+") for a in args):
        return block("強制push（--force / +refspec）は禁止")

    # 2. main / master
    refspecs = args[1:] if len(args) > 1 else []
    targets = [r.split(":")[-1] for r in refspecs] or [args[0] if args else ""]
    if any(t.strip() in ("main", "master", "refs/heads/main", "refs/heads/master") for t in targets):
        return block("main/master への push は持ち主の個別承認が必要")

    try:
        branch = git("branch", "--show-current").strip()
        upstream = f"origin/{branch}"
        has_upstream = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", upstream], cwd=PROJECT_ROOT,
            capture_output=True, text=True).returncode == 0
        base = upstream if has_upstream else "origin/main"
        committed = git("diff", "--name-only", f"{base}..HEAD").splitlines()
        committed_patch = git("diff", f"{base}..HEAD")
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"[push_guard] 警告: 差分の取得に失敗したためチェックを省略します: {exc}", file=sys.stderr)
        return 0

    # 3. 本番ディレクトリ
    prod_touched = [f for f in committed if any(f.startswith(d) for d in PRODUCTION_DIRS)]
    if prod_touched:
        return block(f"本番ディレクトリ（methodology/ data/races/ scripts/）への変更を含む: {prod_touched[:5]}")

    # 4. 例外（承認が必要）
    # 持ち主の明示承認つき通過: 環境変数 PUSH_GUARD_APPROVED_SHA（または push コマンド先頭の
    # PUSH_GUARD_APPROVED_SHA=<sha> 指定）が現在の HEAD のハッシュと完全一致する場合のみ、
    # 例外パス（テスト・.github/・.claude/・CLAUDE.md）のブロックを解除する。
    # main/master・--force・本番保護領域・秘密情報・自己テストは対象外で引き続きブロック。
    head = git("rev-parse", "HEAD").strip()
    approved_match = re.search(r"\bPUSH_GUARD_APPROVED_SHA=([0-9a-f]{40})\b", command)
    approved_sha = approved_match.group(1) if approved_match else os.environ.get("PUSH_GUARD_APPROVED_SHA", "")
    approved = bool(approved_sha) and approved_sha == head
    for f in committed:
        for pattern, label in EXCEPTION_PATH_PATTERNS:
            if pattern.search(f):
                if WORKFLOW_FILE.search(f) and workflow_change_is_safe(f, base):
                    print(f"[push_guard] ワークフロー変更は安全条件を満たすため承認なしで通過: {f}", file=sys.stderr)
                    break
                if approved:
                    print(f"[push_guard] 承認済みSHA({head[:12]})のため例外を通過: {label} -> {f}", file=sys.stderr)
                    break
                return block(f"承認が必要な例外: {label} -> {f}")
    for record in PRE_EXISTING_RECORD_FILES:
        if record in committed:
            removed = subprocess.run(
                ["git", "diff", "--numstat", f"{base}..HEAD", "--", record],
                cwd=PROJECT_ROOT, capture_output=True, text=True).stdout.split()
            if len(removed) >= 2 and removed[1] != "0":
                return block(f"承認が必要な例外: 既存の記録（{record}）の削除・書き換え（削除行 {removed[1]}）")

    # 5. 秘密情報
    added_lines = [ln[1:] for ln in committed_patch.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
    for line in added_lines:
        for pat in SECRET_PATTERNS:
            if pat.search(line):
                return block("秘密情報らしき文字列を含む（内容は表示しません）")

    # 6. 自己テスト
    for cmd in SELFTEST_COMMANDS:
        r = subprocess.run(cmd, cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            return block(f"自己テストが失敗: {' '.join(cmd)}")

    print(f"[push_guard] チェック通過（{len(committed)}ファイル、対象 {base}..HEAD）", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
