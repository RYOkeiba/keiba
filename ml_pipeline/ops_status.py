#!/usr/bin/env python3
"""運用状況JSONの生成（決定論的・ネットワーク不使用）。リポジトリ内の台帳から monitor/public/ops_status.json を作る。
実績（実際の馬券）は存在しない。数値は仮想・推定・実測のラベルを付けて区別する。"""
from __future__ import annotations
import json, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INCIDENTS = [
    {"id": "I-60", "what": "build_alpha_data Run #84 失敗・連鎖停止", "status": "復旧済", "ref": "Issue #60"},
    {"id": "I-78", "what": "build_alpha_data run #94 Failure", "status": "原因特定済・Release公開で解消", "ref": "Issue #78/#89"},
    {"id": "I-pf", "what": "払戻取得の並行実行でキャッシュ上書き（単一プロセス規則違反）", "status": "再取得で復旧・規則を再徹底", "ref": "PDCA.md"},
    {"id": "I-pf2", "what": "payouts_full.py を引数なしで実行し取得が走った", "status": "停止・キャッシュ無事・HANDOVERに注意追記", "ref": "PDCA.md"},
]
AI_ROLES = [
    {"name": "Claude Code", "role": "統括・実装・テスト・運用", "state": "稼働"},
    {"name": "ChatGPT WORK", "role": "独立検証・監査（cx-* ブランチ）", "state": "稼働（T-026 第10ラウンド判定待ち）"},
    {"name": "Gemini", "role": "調査・仮説", "state": "接続断（MCP）"},
    {"name": "Muse（参謀）", "role": "調整・承認の中継", "state": "制限中（解除待ち）"},
]


def git(*a):
    try:
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception:
        return ""


def parse_tasks(text: str):
    rows = []
    for ln in text.splitlines():
        c = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(c) >= 4 and re.match(r"^T-\d", c[0]):
            rows.append({"id": c[0], "title": c[1][:80], "owner": c[2][:30], "status": c[3]})
    return rows


def build() -> dict:
    rows = parse_tasks((ROOT / "coordination/TASKS.md").read_text(encoding="utf-8"))
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    ledger = ROOT / "ml_pipeline/alpha_factory/experiments.jsonl"
    n_ledger = sum(1 for _ in ledger.open(encoding="utf-8")) if ledger.exists() else None
    bt_path = ROOT / "ml_pipeline/betting/results/strategy_backtest.json"
    bt = json.loads(bt_path.read_text(encoding="utf-8")) if bt_path.exists() else {}
    strategies = bt.get("strategies", [])
    v1 = next((s for s in strategies if s["name"] == "V1"), None)
    return {
        "generated_commit": git("rev-parse", "--short", "HEAD"),
        "generated_at": git("log", "-1", "--format=%cI"),
        "labels": {"actual": "実際の馬券購入は無い", "virtual": "仮想（バックテスト・仮想購入）", "estimate": "推定（単勝オッズ由来の期待値）"},
        "strategy": {"engine": "betting-engine v1", "strategies": len(strategies),
                     "baseline": "V1", "baseline_roi_virtual": v1["metrics"]["roi"] if v1 else None,
                     "backtest_races": v1["metrics"]["races"] if v1 else None},
        "data": {"ledger_entries": n_ledger, "release": "alpha-factory-data-v1", "usable_graded_races": 382},
        "tasks": {"counts": counts, "unfinished": [r for r in rows if r["status"] in ("open", "claimed", "blocked")][:30]},
        "ai": AI_ROLES,
        "incidents": INCIDENTS,
        "gates": ["バックテスト基盤(T-026)の独立検証通過まで、結果を仮説採用の根拠にしない", "実馬券・外部支払い・新規有料契約・認証情報公開・不可逆なデータ破壊は自律対象外"],
    }


def selftest():
    r = parse_tasks("| T-001 | a | b | open | x |\n| 説明 |\n| T-002-1 | c | d | done | y |")
    assert [x["id"] for x in r] == ["T-001", "T-002-1"] and r[1]["status"] == "done"
    d = build()
    assert d["tasks"]["counts"] and "labels" in d
    json.dumps(d, ensure_ascii=False)
    print("ops_status.py 自己テストOK")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        out = ROOT / "monitor/public/ops_status.json"
        out.write_text(json.dumps(build(), ensure_ascii=False, indent=1), encoding="utf-8")
        print("wrote", out.relative_to(ROOT))
