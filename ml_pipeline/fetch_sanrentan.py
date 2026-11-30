#!/usr/bin/env python3
"""fetch_sanrentan: レース結果ページの払戻表から三連単(Tan3)の確定払戻を取得し `.cache/payouts_sanrentan.json` に保存する(PDCA#14)。

- 既存の`payouts.json`(単勝・複勝・ワイド・馬連)や`historical_races.json`には触れない(別キャッシュ)。
- 単一プロセス・`scripts/fetch_netkeiba.fetch`(2秒間隔)。25件ごとに増分保存、中断・再開可、エラーは記録して`--retry-errors`で再取得。
- 三連単は**順序あり**: 保存は {race_id: [{"h":[1着,2着,3着], "yen": 100円あたり払戻}]}(同着等で複数エントリあり得る)|{"error": "..."}。
使い方: python3 fetch_sanrentan.py --from-preds [--limit N] [--retry-errors] / --selftest
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

try:
    from bs4 import BeautifulSoup
except ImportError:  # pragma: no cover
    BeautifulSoup = None

CACHE_DIR = Path(__file__).resolve().parent / ".cache"
CACHE_PATH = CACHE_DIR / "payouts_sanrentan.json"
RESULT_URL = "https://race.netkeiba.com/race/result.html?race_id={race_id}"


def parse_sanrentan(html: str) -> list[dict]:
    """三連単の払戻を [{"h":[1着,2着,3着], "yen": int}] で返す。馬番の組数と払戻額の数が不一致ならValueError。"""
    if BeautifulSoup is None:
        raise RuntimeError("bs4が必要です")
    soup = BeautifulSoup(html, "html.parser")
    tr = soup.select_one("table.Payout_Detail_Table tr.Tan3")
    if tr is None:
        return []
    result_td, payout_td = tr.find("td", class_="Result"), tr.find("td", class_="Payout")
    if result_td is None or payout_td is None:
        return []
    groups = [[int(s.get_text(strip=True)) for s in ul.find_all("span") if s.get_text(strip=True).isdigit()]
              for ul in result_td.find_all("ul")]
    groups = [g for g in groups if g]
    span = payout_td.find("span")
    yens = [int(m.group(1).replace(",", "")) for s in (span.stripped_strings if span else [])
            for m in [re.search(r"([\d,]+)円", s)] if m]
    if len(groups) != len(yens) or any(len(g) != 3 for g in groups):
        raise ValueError(f"三連単: 馬番の組{len(groups)}件と払戻額{len(yens)}件が不一致、または3頭でない")
    return [{"h": g, "yen": y} for g, y in zip(groups, yens)]


def load_cache(path: Path | None = None) -> dict:
    path = path or CACHE_PATH
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_cache(cache: dict, path: Path | None = None) -> None:
    path = path or CACHE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def fetch_all(race_ids: list[str], fetch_fn, cache: dict, path: Path | None = None, retry_errors: bool = False,
              save_every: int = 25, limit: int | None = None) -> dict:
    todo = [r for r in race_ids if r not in cache or (retry_errors and isinstance(cache[r], dict) and "error" in cache[r])]
    if limit is not None:
        todo = todo[:limit]
    for i, rid in enumerate(todo, 1):
        try:
            res = parse_sanrentan(fetch_fn(RESULT_URL.format(race_id=rid)))
            cache[rid] = res if res else {"error": "三連単の払戻表なし"}
        except Exception as e:  # noqa: BLE001 — 1件の失敗で全体を止めない
            cache[rid] = {"error": f"{type(e).__name__}: {e}"[:200]}
        if i % save_every == 0:
            save_cache(cache, path)
            print(f"[fetch_sanrentan] {i}/{len(todo)} 件処理", flush=True)
    save_cache(cache, path)
    return cache


def test_race_ids_from_preds(tag: str = "pdca9", label: str = "win") -> list[str]:
    from run_pdca4 import preds_cache_path
    c = json.loads(preds_cache_path(tag, label, "mod").read_text(encoding="utf-8"))
    models = c["scopes"]["全レース版"]["models"]
    name = next(k for k in models if k.startswith("①"))
    return sorted({r["race_id"] for w in models[name] for r in w["test"]})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-preds", action="store_true", help="系統C(preds_pdca9_win.json)のTestレースの三連単払戻を取得")
    ap.add_argument("--retry-errors", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        html = (CACHE_DIR / "sample_result.html").read_text(encoding="utf-8", errors="ignore")
        p = parse_sanrentan(html)
        assert p == [{"h": [9, 15, 14], "yen": 140270}], p  # 2025年菊花賞: 順序あり(1着9・2着15・3着14)
        print("parse_sanrentan: 実HTML(2025年菊花賞)の三連単 9→15→14 = 140,270円(順序あり)を正しく抽出")
        assert parse_sanrentan("<html></html>") == [], "払戻表が無ければ空"
        dead = html.replace("<span>140,270円</span>", "<span>140,270円<br />90,000円</span>")
        try:
            parse_sanrentan(dead)
            raise SystemExit("組数と払戻額数の不一致を検出できていない")
        except ValueError:
            print("parse_sanrentan: 組数と払戻額数の不一致はValueError(推測で埋めない)")
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp) / "t.json"
            calls = []

            def fake(url):
                calls.append(url)
                if "BAD" in url:
                    raise RuntimeError("net")
                return html
            c = fetch_all(["R1", "BAD", "R2"], fake, {}, path=tp, save_every=1)
            assert c["R1"][0]["yen"] == 140270 and "error" in c["BAD"] and len(calls) == 3
            c = fetch_all(["R1", "BAD", "R3"], fake, load_cache(tp), path=tp)
            assert len(calls) == 4, "取得済み・エラー済みは再取得しない(R3のみ)"
            fetch_all(["BAD"], fake, load_cache(tp), path=tp, retry_errors=True)
            assert len(calls) == 5
        print("fetch_all: 増分保存・再開・エラー記録・--retry-errorsを確認")
        print("fetch_sanrentan.py 自己テストすべてOK")
        sys.exit(0)
    if a.from_preds:
        from fetch_historical_results import netkeiba_fetch
        ids = test_race_ids_from_preds()
        cache = load_cache()
        print(f"[fetch_sanrentan] 対象{len(ids)}レース、取得済み{sum(1 for r in ids if r in cache)}", flush=True)
        fetch_all(ids, netkeiba_fetch, cache, retry_errors=a.retry_errors, limit=a.limit)
        c = load_cache()
        ok = sum(1 for r in ids if r in c and isinstance(c[r], list))
        print(f"[fetch_sanrentan] 完了: 成功{ok}/{len(ids)}、エラー{sum(1 for r in ids if r in c and isinstance(c[r], dict))}")
