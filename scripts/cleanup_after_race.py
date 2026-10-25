#!/usr/bin/env python3
"""【廃止・2026-10-25】collection.md削除方針は撤回された（再現性確保のため、外部監査を
受けて持ち主確認済み）。data/races/配下のcollection.mdは今後削除せず永続保存する。
このスクリプトは参考用に残すが、通常サイクルでは呼び出さない（cycle_audit.md参照）。

---（旧docstring、経緯の記録として残す）---
レース結果処理・フィードバック記録が終わった後、collection.md(収集ファイル)を削除する。

予想(prediction.md)と結果・反省(feedback_log.mdへの追記)はcollection.mdとは別の場所に
残るため、このファイルを消しても記録は失われない。

運用:
  1. 結果処理（帳簿・結果と反省への記録）が完了している
  2. feedback_log.md に該当レースのエントリが追記済みである
  の両方を満たしたレースについて、data/races/{レース}/collection.md を削除する。

使い方: cleanup_after_race.py <レースディレクトリ名> [--dry]
  例: cleanup_after_race.py 2026-10-25_菊花賞
"""
import sys
from pathlib import Path

DATA_RACES = Path(__file__).resolve().parent.parent / "data" / "races"
FEEDBACK_LOG = Path(__file__).resolve().parent.parent / "methodology" / "feedback_log.md"


def race_has_feedback(race_name: str) -> bool:
    if not FEEDBACK_LOG.exists():
        return False
    text = FEEDBACK_LOG.read_text(encoding="utf-8")
    # feedback_log.md の "### {レース名}" 見出しがあるかで判定する簡易チェック
    race_label = race_name.split("_", 1)[1] if "_" in race_name else race_name
    return f"### {race_label}" in text


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry" in sys.argv
    force = "--i-know-this-is-deprecated" in sys.argv
    if not force:
        # コメントで「廃止」と書くだけでは、実行自体は止まらない（2026-10-25、
        # 外部監査3回目で指摘）。削除方針の撤回を機械的にも強制する。
        print(
            "このスクリプトは廃止されています。collection.mdは結果確認後も削除せず、"
            "永続保存する方針に変更されました（methodology/verification_design.md、"
            "持ち主確認済み2026-10-25）。それでも実行する強い理由がある場合のみ、"
            "--i-know-this-is-deprecated を付けて再実行してください。",
            file=sys.stderr,
        )
        sys.exit(3)
    if not args:
        print("使い方: cleanup_after_race.py <レースディレクトリ名> [--dry] --i-know-this-is-deprecated",
              file=sys.stderr)
        sys.exit(1)
    race_name = args[0]
    race_dir = DATA_RACES / race_name
    collection = race_dir / "collection.md"

    if not collection.exists():
        print(f"{collection} は既に存在しません（削除済みか未作成）")
        return

    if not race_has_feedback(race_name):
        print(f"feedback_log.md に {race_name} のエントリが見つかりません。"
              f"結果・フィードバック記録が先です。削除しません。", file=sys.stderr)
        sys.exit(2)

    if dry:
        print(f"削除予定: {collection}")
    else:
        collection.unlink()
        print(f"削除しました: {collection}")


if __name__ == "__main__":
    main()
