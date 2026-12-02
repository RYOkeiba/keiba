#!/usr/bin/env python3
"""全券種の確定払戻の取得（単勝・複勝・馬連・ワイド・三連複）。既存の fetch_payouts.py は変更せず、拡張して再利用する。

- 対象: data/reference/race_index.json の G1〜G3 平地（発走前の情報ではなく、精算専用の確定払戻）。
- 単一プロセス・scripts/fetch_netkeiba.fetch（レート制限つき）。25件ごとに増分保存、中断・再開可。
- 保存: ml_pipeline/.cache/payouts_full.json（gitignored）。結果の要約は betting/results/ にコミットする。
使い方: python3 betting/payouts_full.py [--limit N] / --selftest
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "scripts"))

import fetch_payouts as fp  # noqa: E402

fp.ROW_CLASS["Fuku3"] = "fuku3"  # 三連複（馬番3頭のグループ）
fp.PAIR_TICKETS.add("fuku3")
CACHE = fp.CACHE_DIR / "payouts_full.json"


def load() -> dict:
    return json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}


def save(cache: dict) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CACHE)


def race_ids() -> list[str]:
    idx = json.loads((HERE.parent.parent / "data" / "reference" / "race_index.json").read_text(encoding="utf-8"))
    return sorted(r["race_id"] for r in idx["races"])


def fetch_all(ids: list[str], fetch_fn, cache: dict, limit: int | None = None) -> dict:
    todo = [r for r in ids if r not in cache or "error" in cache[r]]
    if limit is not None:
        todo = todo[:limit]
    for i, rid in enumerate(todo, 1):
        try:
            parsed = fp.parse_payouts(fetch_fn(fp.RESULT_URL.format(race_id=rid)))
            cache[rid] = parsed if parsed else {"error": "払戻表なし"}
        except Exception as exc:  # noqa: BLE001 — 1件の失敗で止めない（エラーとして記録し、推測で埋めない）
            cache[rid] = {"error": f"{type(exc).__name__}: {exc}"[:200]}
        if i % 25 == 0:
            save(cache)
            print(f"[payouts_full] {i}/{len(todo)}", flush=True)
    save(cache)
    return cache


def selftest() -> None:
    html = """<table class="Payout_Detail_Table"><tr class="Tansho"><td class="Result"><div><span>4</span></div></td>
    <td class="Payout"><span>270円</span></td></tr>
    <tr class="Fuku3"><td class="Result"><ul><li><span>3</span></li><li><span>4</span></li><li><span>7</span></li></ul></td>
    <td class="Payout"><span>11,010円</span></td></tr></table>"""
    out = fp.parse_payouts(html)
    assert out["tansho"] == [{"h": [4], "yen": 270}], out
    assert out["fuku3"] == [{"h": [3, 4, 7], "yen": 11010}], out
    print("payouts_full.py 自己テストOK（三連複の払戻の解釈）")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--ids-file", help="取得するレースIDのJSON配列（既定は race_index の全レース）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    else:
        from fetch_netkeiba import fetch
        ids = json.loads(Path(a.ids_file).read_text(encoding="utf-8")) if a.ids_file else race_ids()
        c = fetch_all(ids, fetch, load(), a.limit)
        ok = sum(1 for i in ids if i in c and "error" not in c[i])
        print(f"[payouts_full] 完了 取得{ok}件 / エラー{len(ids) - ok}件 / 対象{len(ids)}件")
