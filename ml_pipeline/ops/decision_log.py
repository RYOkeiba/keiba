#!/usr/bin/env python3
"""判断の記録と再現性（設計 11節 #10）と、完全な記憶の目次（12節 #8）。

- 自律判断（登録・採否・反映・切り戻し・停止）は decisions.jsonl に追記のみで残す（書換え・削除不可）。
  各行: 日時、種別、主体、理由、参照（入力ファイルの sha256）、結果。
- 目次: 台帳 experiments.jsonl の仮説を、ID・状態・登録日で一覧化した markdown を生成（決定的）。
"""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DECISIONS = HERE.parents[1] / "monitor/public/loop/decisions.jsonl"
LEDGER = HERE.parents[0] / "alpha_factory/experiments.jsonl"
INDEX = HERE.parents[1] / "monitor/public/loop/index.md"
KINDS = {"register", "decide", "reflect", "rollback", "halt", "analysis"}


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else "missing"


def append(path: Path, kind: str, actor: str, reason: str, refs: dict, result: str, at: str) -> dict:
    if kind not in KINDS:
        raise ValueError(f"未知の種別: {kind}")
    if not reason.strip():
        raise ValueError("理由が空の判断は記録しない")
    rec = {"at": at, "kind": kind, "actor": actor, "reason": reason, "refs": refs, "result": result}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    return rec


def write_index(ledger_path: Path, out: Path) -> str:
    rows = []
    if ledger_path.exists():
        for line in ledger_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    seen = {}
    for r in rows:  # 同一IDは最初の登録を採る（台帳の不変規則に従う）
        seen.setdefault(r["hypothesis_id"], r)
    lines = ["# 実験の目次（自動生成・台帳から）", "", "| ID | 状態 | 登録日 | 根拠（先頭） |", "|---|---|---|---|"]
    for hid in sorted(seen):
        r = seen[hid]
        why = (r.get("rationale") or "").replace("|", "／")[:60]
        lines.append(f"| {hid} | {r.get('status')} | {r.get('created_at')} | {why} |")
    text = "\n".join(lines) + "\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return text


def selftest() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "dec.jsonl"
        r = append(p, "decide", "claude", "閾値未満のため登録せず", {"analysis": sha256_of(LEDGER)}, "skip", "2026-12-02T00:00:00Z")
        assert r["refs"]["analysis"] != "missing" or not LEDGER.exists()
        n = len(p.read_text(encoding="utf-8").splitlines())
        assert n == 1
        try:
            append(p, "decide", "claude", "  ", {}, "x", "t"); raise AssertionError("空の理由が受理された")
        except ValueError:
            pass
        try:
            append(p, "unknown", "claude", "x", {}, "x", "t"); raise AssertionError("未知の種別が受理された")
        except ValueError:
            pass
        assert len(p.read_text(encoding="utf-8").splitlines()) == n, "拒否された記録が書かれた"
        # 目次（同一ID重複を1行に）
        lg = Path(d) / "l.jsonl"
        lg.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in [
            {"hypothesis_id": "AF-X-1", "status": "preregistered", "created_at": "2026-12-01", "rationale": "a|b"},
            {"hypothesis_id": "AF-X-1", "status": "killed", "created_at": "2026-12-01", "rationale": "dup"}]) + "\n", encoding="utf-8")
        t1 = write_index(lg, Path(d) / "i.md"); t2 = write_index(lg, Path(d) / "i2.md")
        assert t1 == t2 and t1.count("AF-X-1") == 1 and "a／b" in t1, t1
    print("decision_log.py 自己テストOK（追記のみ・理由必須・種別検査・目次の決定性）")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--index", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest(); sys.exit(0)
    if a.index:
        write_index(LEDGER, INDEX); print("wrote", INDEX.name)
