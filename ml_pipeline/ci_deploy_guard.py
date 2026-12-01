#!/usr/bin/env python3
"""CI用ガード(deploy_monitor.yml から使用): ダッシュボードJSONの再生成が壊れても公開サイトを壊さない。

サブコマンド:
  backup   <json> <backup>        : コミット済みのJSONをフォールバックとして退避
  validate <json> <backup>        : 再生成後のJSONを検証し、不正ならフォールバックへ戻す(終了コードは常に0)
  health   <json>                 : GITHUB_TOKEN があれば collection ワークフローの直近実行状況をJSONへ書き込む(失敗時は何もしない)
--selftest : 自己テスト
本番ディレクトリ(methodology/ data/races/ scripts/)は読まない・書かない。秘密情報は出力しない。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

REQUIRED_KEYS = ("generated_at", "hud", "timeline", "picks", "results", "bankroll", "evolution")


def is_valid(path: Path) -> tuple[bool, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return False, f"JSONとして読めない: {type(exc).__name__}"
    if not isinstance(data, dict):
        return False, "トップレベルがオブジェクトでない"
    missing = [k for k in REQUIRED_KEYS if k not in data]
    if missing:
        return False, f"必須キー欠落: {missing}"
    if not isinstance(data["timeline"], dict) or not isinstance(data["timeline"].get("races"), list):
        return False, "timeline.races が配列でない"
    return True, "ok"


def validate_or_restore(json_path: Path, backup: Path) -> str:
    ok, why = is_valid(json_path) if json_path.exists() else (False, "出力ファイルが無い")
    if ok:
        return "regenerated"
    if backup.exists() and is_valid(backup)[0]:
        shutil.copyfile(backup, json_path)
        print(f"::warning::ダッシュボード再生成が不正({why})のため、コミット済みのJSONへフォールバックしました")
        return "fallback"
    print(f"::error::再生成が不正({why})で、有効なフォールバックもありません")
    return "failed"


def patch_health(json_path: Path, fetch=None) -> str:
    """timeline.pipeline_health を GitHub API の直近実行で更新する。取得失敗なら既存値のまま。"""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY")
    if fetch is None:
        if not token or not repo:
            return "skipped(no token)"

        def fetch():
            req = urllib.request.Request(
                f"https://api.github.com/repos/{repo}/actions/workflows/ml_pipeline_collection.yml/runs?per_page=1",
                headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310 (固定ホストのHTTPS)
                return json.loads(r.read())
    try:
        runs = fetch().get("workflow_runs") or []
        if not runs:
            return "skipped(no runs)"
        run = runs[0]
        data = json.loads(json_path.read_text(encoding="utf-8"))
        data["timeline"]["pipeline_health"] = {"status": "ok", "last_run_at": run["created_at"],
                                               "last_conclusion": run["conclusion"], "html_url": run.get("html_url")}
        json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return "patched"
    except Exception as exc:  # noqa: BLE001
        return f"skipped({type(exc).__name__})"


def selftest() -> None:
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        good = {k: ({"races": []} if k == "timeline" else {}) for k in REQUIRED_KEYS}
        good["picks"] = good["results"] = []
        bk, out = d / "bk.json", d / "out.json"
        bk.write_text(json.dumps(good), encoding="utf-8")
        # 正常: そのまま採用
        out.write_text(json.dumps({**good, "generated_at": "NEW"}), encoding="utf-8")
        assert validate_or_restore(out, bk) == "regenerated" and json.loads(out.read_text())["generated_at"] == "NEW"
        # 壊れたJSON・キー欠落・出力なし → フォールバック
        for bad in ("{not json", json.dumps({"hud": {}}), json.dumps([1]), json.dumps({**good, "timeline": {"races": "x"}})):
            out.write_text(bad, encoding="utf-8")
            assert validate_or_restore(out, bk) == "fallback" and is_valid(out)[0], bad
        out.unlink()
        assert validate_or_restore(out, bk) == "fallback" and out.exists()
        # フォールバックも無い/不正 → failed
        bk.write_text("{", encoding="utf-8"); out.write_text("{", encoding="utf-8")
        assert validate_or_restore(out, bk) == "failed"
        # ヘルス更新: 取得成功/失敗/空
        out.write_text(json.dumps(good), encoding="utf-8")
        run = {"workflow_runs": [{"created_at": "2026-12-01T00:00:00Z", "conclusion": "success", "html_url": "u"}]}
        assert patch_health(out, fetch=lambda: run) == "patched"
        assert json.loads(out.read_text())["timeline"]["pipeline_health"]["last_conclusion"] == "success"
        def boom(): raise OSError("net")
        before = out.read_text()
        assert patch_health(out, fetch=boom).startswith("skipped") and out.read_text() == before
        assert patch_health(out, fetch=lambda: {"workflow_runs": []}) == "skipped(no runs)"
    print("ci_deploy_guard.py 自己テストOK(正常採用・破損→フォールバック・フォールバック無し→failed・ヘルス更新/失敗時不変)")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--selftest"]:
        selftest()
    elif a[:1] == ["backup"]:
        shutil.copyfile(a[1], a[2]) if Path(a[1]).exists() else print("::warning::コミット済みJSONなし")
    elif a[:1] == ["validate"]:
        res = validate_or_restore(Path(a[1]), Path(a[2]))
        print(f"dashboard_data: {res}")
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            open(out, "a").write(f"result={res}\n")
        sys.exit(1 if res == "failed" else 0)
    elif a[:1] == ["health"]:
        print(f"pipeline_health: {patch_health(Path(a[1]))}")
    else:
        print(__doc__)
        sys.exit(2)
