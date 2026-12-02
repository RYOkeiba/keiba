#!/usr/bin/env python3
"""L2 仮説登録（自律改善ループ）。誤差分析（L1）の結果から、事前定義テンプレートに当てはまる仮説だけを台帳へ登録する。

- 候補テンプレートは `loop_candidates.json` に固定（追加・変更はレビュー対象）。
- 登録条件: 誤差の種類の件数 >= min_count かつ 割合 >= min_share。閾値未満なら登録しない（記録のみ）。
- 登録時点で固定: 評価基準（ledger.STANDARD_EVALUATION）、データ窓、補正方法（holm）、仮説ID。
- 同じ仮説IDの再登録は ledger が拒否する（不変）。結果を見て基準を変える場合は新しい ID を使う。
- 評価の物差し（指標・閾値・終了条件・補正）は本スクリプトで変更しない（L5 境界）。
- 外部データの取得や契約は行わない。requires_owner_decision=true の候補は登録せず Issue 相当として記録のみ。
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path

try:
    from . import ledger  # type: ignore
except ImportError:  # 直接実行
    import ledger  # type: ignore

HERE = Path(__file__).resolve().parent
CANDIDATES = HERE / "loop_candidates.json"
LEDGER = HERE / "experiments.jsonl"


def select(analysis: dict, candidates: list[dict]) -> tuple[list[dict], list[dict]]:
    """登録すべき候補と、閾値未満などで見送った候補を返す（決定的）。"""
    n = analysis.get("n_races", 0)
    causes = analysis.get("causes", {})
    register, skipped = [], []
    for c in sorted(candidates, key=lambda x: x["id"]):
        cnt = causes.get(c["trigger_cause"], 0)
        share = cnt / n if n else 0.0
        reason = None
        if c.get("requires_owner_decision"):
            reason = "持ち主判断（L5）が必要。自律では登録しない"
        elif cnt < c["min_count"] or share < c["min_share"]:
            reason = f"閾値未満（件数 {cnt} / 基準 {c['min_count']}、割合 {share:.2f} / 基準 {c['min_share']}）"
        row = {"id": c["id"], "trigger_cause": c["trigger_cause"], "count": cnt, "share": round(share, 4)}
        (skipped if reason else register).append({**row, "reason": reason} if reason else row)
    return register, skipped


def build_record(c: dict, analysis: dict, created_at: str) -> dict:
    return {
        "schema": ledger.SCHEMA,
        "hypothesis_id": c["id"],
        "status": "preregistered",
        "created_at": created_at,
        "rationale": f"L1 誤差分析: 「{c['trigger_cause']}」が {analysis.get('n_races')} レース中に発生。{c['description']}",
        "basis": ["loop_analysis:monitor/public/loop/error_analysis.json", c["source"]],
        "parent_hypothesis_id": None,
        "signature": c["signature"],
        "data": c["data"],
        "code_sha": "pending",
        "evaluation": dict(ledger.STANDARD_EVALUATION),
        "budget": dict(ledger.STANDARD_BUDGET),
        "result": None,
        "rejection_reason": None,
        "next_decision": "週次評価（L3）で未使用データにより判定",
    }


def register(analysis: dict, candidates: list[dict], ledger_path: Path, created_at: str) -> dict:
    """閾値を満たす候補を台帳へ登録する。既に同じIDがあれば何もしない（冪等・不変）。"""
    reg, skipped = select(analysis, candidates)
    done, already = [], []
    existing = {r.get("hypothesis_id") for r in ledger.load(ledger_path)}
    by_id = {c["id"]: c for c in candidates}
    for row in reg:
        if row["id"] in existing:
            already.append(row["id"])
            continue
        ledger.append(ledger_path, build_record(by_id[row["id"]], analysis, created_at))
        done.append(row["id"])
    return {"registered": done, "already": already, "skipped": skipped}


def selftest() -> None:
    import tempfile
    cands = json.loads(CANDIDATES.read_text(encoding="utf-8"))
    cands_ok = [c for c in cands if not c.get("requires_owner_decision")]
    # 1) 閾値未満 → 登録なし
    low = {"n_races": 12, "causes": {"◎が3着外（印の誤り）": 2}}
    r, s = select(low, cands)
    assert r == [] and s, (r, s)
    # 2) 閾値以上 → 登録対象
    high = {"n_races": 10, "causes": {"◎が3着外（印の誤り）": 6}}
    r, _ = select(high, cands)
    assert [x["id"] for x in r] == [c["id"] for c in cands_ok if c["trigger_cause"] == "◎が3着外（印の誤り）" and c["min_count"] <= 6 and 0.6 >= c["min_share"]], r
    # 3) 持ち主判断の候補は登録しない
    assert all(not c["id"].startswith("AF-L-OWNER") for c in cands_ok)
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "l.jsonl"
        res = register(high, cands, p, "2026-12-02")
        assert res["registered"], res
        # 4) 同じIDの再登録は追記しない（冪等・不変）
        n_before = len(p.read_text(encoding="utf-8").splitlines())
        res2 = register(high, cands, p, "2026-12-02")
        assert res2["registered"] == [] and res2["already"], res2
        assert len(p.read_text(encoding="utf-8").splitlines()) == n_before, "再登録で追記された"
    print("loop_register.py 自己テストOK（閾値・持ち主判断の除外・決定性・ID不変）")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--analysis", default=str(HERE.parent.parent / "monitor/public/loop/error_analysis.json"))
    ap.add_argument("--date", default="")
    ap.add_argument("--register", action="store_true", help="閾値を満たす候補を台帳へ登録する（既定は判定のみ）")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    else:
        analysis = json.loads(Path(a.analysis).read_text(encoding="utf-8"))
        cands = json.loads(CANDIDATES.read_text(encoding="utf-8"))
        if a.register:
            print(json.dumps(register(analysis, cands, LEDGER, a.date or "unspecified"), ensure_ascii=False))
        else:
            print(json.dumps(select(analysis, cands), ensure_ascii=False))
