#!/usr/bin/env python3
"""実手順の機械的強制（Claude Codeレポートの「Stop Hook」発想の応用）。

過去の実例（cycle_audit.md 2026-10-25「全36レース処理完了」誤報告）のように、
Claudeの自己管理だけでは手順の抜け漏れが起きる。これをHookで機械的に止める。

2つのチェックを1スクリプトに同居させ、呼び出し元イベント名で分岐する:

1. PreToolUse（Write/Edit/Bash）: data/races/*/collection.md を新規作成する前に、
   同じrace_idで scripts/race_data_audit.py がPASSしたログ
   (data/.audit_log.jsonl) があるか確認する。無ければブロック。
   当初はWriteツールのみを監視していたが、EditツールやBashのheredoc/リダイレクト
   （`cat > .../collection.md <<EOF`等）で作成すればチェックを素通りできる抜け道が
   あった（2026-10-25の外部監査で指摘、修正）。3ツールとも監視する。

2. Stop: セッション終了時、gitで未コミットの data/races/*/prediction.md が
   あれば、(a) feedback_log.md にそのレースの記載があるか、
   (b) data/.discord_log.jsonl にprediction.md更新後の送信ログがあるか、
   の両方を確認する。欠けていればブロックし、Claudeに続行させる。

いずれもログファイルが無い・壊れている場合は安全側（素通し）に倒す
（手順強制のための仕組みで本来の作業を止めてはいけない）。
"""
import json
import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
AUDIT_LOG = PROJECT_ROOT / "data" / ".audit_log.jsonl"
DISCORD_LOG = PROJECT_ROOT / "data" / ".discord_log.jsonl"
FEEDBACK_LOG = PROJECT_ROOT / "methodology" / "feedback_log.md"

RACE_ID_PATTERNS = [
    re.compile(r"race_id[\s　]*[:=][\s　]*(\d{6,})"),
    re.compile(r"race_id[\s　]+(\d{6,})"),
]


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def extract_race_id(text: str) -> str | None:
    for pat in RACE_ID_PATTERNS:
        m = pat.search(text)
        if m:
            return m.group(1)
    return None


BASH_COLLECTION_PATH_RE = re.compile(r"[\w./\-　]*data/races/[\w./\-　]*collection\.md")


def extract_write_candidates(tool_name: str, tool_input: dict) -> list[tuple[str, str]]:
    """ツールごとに(対象ファイルパス, 書き込まれるテキスト)の候補を返す。
    Bashはheredoc/リダイレクトでcollection.mdを作る経路を塞ぐため、コマンド文字列から
    パスらしき箇所を正規表現で拾う（厳密な構文解析はしない。false negativeより
    false positiveの方が安全側＝素通りよりブロックの方がまだ良いため）。"""
    if tool_name == "Write":
        return [(tool_input.get("file_path", "") or "", tool_input.get("content", "") or "")]
    if tool_name == "Edit":
        file_path = tool_input.get("file_path", "") or ""
        new_string = tool_input.get("new_string", "") or ""
        # 外部監査3回目で指摘: new_stringだけ見ると、既存ファイルの別箇所に
        # race_idがあってこの編集差分には出てこないケースでrace_id未検出扱いになり、
        # チェックを素通りしてしまう。編集前のファイル全文も合わせて見る
        # （編集前全文にrace_idがあれば、それが監査対象として正しく検出される）。
        existing = ""
        try:
            p = Path(file_path)
            if not p.is_absolute():
                p = PROJECT_ROOT / file_path
            if p.exists():
                existing = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            pass
        return [(file_path, existing + "\n" + new_string)]
    if tool_name == "Bash":
        command = tool_input.get("command", "") or ""
        paths = BASH_COLLECTION_PATH_RE.findall(command)
        return [(p, command) for p in paths]
    return []


def check_pretooluse_write(payload: dict) -> int:
    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input", {}) or {}

    for file_path, content in extract_write_candidates(tool_name, tool_input):
        if "collection.md" not in file_path or "data/races" not in file_path.replace("\\", "/"):
            continue

        race_id = extract_race_id(content)
        if not race_id:
            # race_idが書かれていない（テスト等の簡易ファイル）は対象外、素通し
            continue

        entries = read_jsonl(AUDIT_LOG)
        matching_pass = [e for e in entries if e.get("race_id") == race_id and e.get("passed") is True]
        non_historical_pass = [e for e in matching_pass if e.get("historical") is not True]
        # ディレクトリ名に「テスト」を含む場合のみ、--historicalのPASSログを許可する
        # （手順テスト・バックテストの正規の用途）。それ以外（本番の実レース収集）では、
        # --historicalのPASSだけでは認めず、非historicalな新規監査を要求する。
        # 以前は historical=True のPASSでも常に通していたため、過去レース手順テスト用の
        # 緩いPASSログが本番のcollection.md作成にも使えてしまう抜け道があった
        # （2026-10-25、外部監査4回目で指摘、修正）。
        is_test_path = "テスト" in file_path
        if is_test_path and matching_pass:
            continue
        if non_historical_pass:
            continue
        if matching_pass:
            # historicalなPASSしか無く、本番の実レース収集とみなされるパス
            print(
                f"ブロック: race_id={race_id} のPASSログは--historical（過去レース手順テスト用）"
                f"のものしかありません。本番の実レース収集では--historical無しで"
                f"`python3 scripts/race_data_audit.py {race_id}` を再実行してください"
                f"（過去レース手順テストなら、レースディレクトリ名に「テスト」を含めること）。",
                file=sys.stderr,
            )
            return 2

        print(
            f"ブロック: race_id={race_id} のcollection.mdを作成しようとしていますが、"
            f"scripts/race_data_audit.pyのPASSログが見つかりません。"
            f"先に `python3 scripts/race_data_audit.py {race_id}` を実行してPASSを"
            f"確認してください（CLAUDE.md: 収集前に必ず実行、異常なら止める）。",
            file=sys.stderr,
        )
        return 2
    return 0


def git_unstaged_prediction_files() -> list[Path]:
    try:
        # --untracked-files=all: 新規ディレクトリを "?? dir/" にまとめず個別ファイルで
        # 列挙させる。data/races配下のみに絞っているので全体スキャンの負荷は小さい。
        out = subprocess.run(
            ["git", "-c", "core.quotePath=false", "status", "--porcelain",
             "--untracked-files=all", "--", "data/races"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout
    except Exception:
        return []
    files = []
    for line in out.splitlines():
        # porcelain format: "XY path" (Xとpathの間に空白、pathは行末まで)
        path_part = line[3:].strip()
        if path_part.endswith("prediction.md"):
            files.append(PROJECT_ROOT / path_part)
    return files


METHODOLOGY_VERSION_RE = re.compile(r"手法バージョン.*?@[0-9a-fA-F]{6,}")


def check_stop() -> int:
    pending = git_unstaged_prediction_files()
    if not pending:
        return 0

    feedback_text = FEEDBACK_LOG.read_text(encoding="utf-8") if FEEDBACK_LOG.exists() else ""
    discord_entries = [e for e in read_jsonl(DISCORD_LOG) if e.get("status") in (200, 204)]

    missing = []
    for p in pending:
        if not p.exists():
            continue
        race_label = p.parent.name  # 例: 2025-11-23_マイルCSテスト
        race_name_part = race_label.split("_", 1)[-1] if "_" in race_label else race_label
        content = p.read_text(encoding="utf-8", errors="replace")

        has_feedback = race_name_part in feedback_text or race_label in feedback_text
        if not has_feedback:
            missing.append(f"- {race_label}: methodology/feedback_log.md に記載がありません")

        # 外部監査3回目で指摘: methodology_version.pyはあるが、実際にprediction.mdへ
        # 記録することを強制する仕組みが無く、既存の記録は「unknown」のままだった。
        # gitハッシュ記録を機械的に要求する（CLAUDE.md: python3 scripts/methodology_version.py）。
        if not METHODOLOGY_VERSION_RE.search(content):
            missing.append(f"- {race_label}: prediction.mdの「手法バージョン」欄にgitハッシュが"
                            f"記録されていません（`python3 scripts/methodology_version.py`の"
                            f"出力を記載すること。例: 手法バージョン: prediction_prompt@abc1234）")

        # 外部監査3回目で指摘: 以前は「直近の成功通知のタイムスタンプ」だけを見ており、
        # 無関係な別レースの通知が条件を満たしてしまう可能性があった。
        # content_head（通知本文の先頭80文字）にこのレース名が含まれる通知があるかで判定する。
        has_matching_discord = any(race_name_part in e.get("content_head", "") for e in discord_entries)
        if not has_matching_discord:
            if discord_entries:
                missing.append(f"- {race_label}: このレース名を含むDiscord通知ログが見つかりません"
                                f"（他レースの通知はあるが、該当レースのものが無い）")
            else:
                missing.append(f"- {race_label}: Discord通知ログ(data/.discord_log.jsonl)が空です")

    if not missing:
        return 0

    print(
        "ブロック: 未コミットのprediction.mdがありますが、本番手順"
        "（Discord通知・feedback_log記載）が未完了の可能性があります。\n"
        + "\n".join(missing)
        + "\n完了させてから終了してください（手順が不要なテスト等なら、理由を一言添えて続行可）。",
        file=sys.stderr,
    )
    return 2


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0

    event = payload.get("hook_event_name", "")
    if event == "PreToolUse" and payload.get("tool_name") in ("Write", "Edit", "Bash"):
        return check_pretooluse_write(payload)
    if event == "Stop":
        return check_stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
