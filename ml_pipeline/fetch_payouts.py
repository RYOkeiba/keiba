#!/usr/bin/env python3
"""fetch_payouts: レース結果ページ(race.netkeiba.com/race/result.html)の払戻表から、
単勝・複勝・ワイド・馬連の確定払戻を取得し `.cache/payouts.json` に保存する(PDCA#11)。

- 既存の historical_races.json(単勝データ)や collection_pipeline には一切触れない(別キャッシュ)。
- 単一プロセス・scripts/fetch_netkeiba.fetch(2秒間隔のレート制限込み)を使う。日単位ではなく
  レース単位で逐次、25件ごとに増分保存し、中断・再開できる(取得済みはスキップ)。
- 実HTML(.cache/sample_result.html、2025年菊花賞)の `table.Payout_Detail_Table` 構造に基づく:
  tr.Tansho/Fukusho/Wakuren/Umaren/Wide、`td.Result`に馬番、`td.Payout`に`<br>`区切りの払戻額(円/100円)。
保存形式: {race_id: {"tansho":[{"h":[9],"yen":380}], "fukusho":[...], "wide":[...], "umaren":[...]}
           | {"error": "..."}}
使い方: python3 fetch_payouts.py --from-preds [--limit N] [--retry-errors] / python3 fetch_payouts.py --selftest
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
PAYOUT_CACHE_PATH = CACHE_DIR / "payouts.json"
RESULT_URL = "https://race.netkeiba.com/race/result.html?race_id={race_id}"
ROW_CLASS = {"Tansho": "tansho", "Fukusho": "fukusho", "Wide": "wide", "Umaren": "umaren"}
PAIR_TICKETS = {"wide", "umaren"}


def _yen_list(td) -> list[int]:
    out = []
    span = td.find("span")
    for s in (span.stripped_strings if span else []):
        m = re.search(r"([\d,]+)円", s)
        if m:
            out.append(int(m.group(1).replace(",", "")))
    return out


def parse_payouts(html: str) -> dict:
    """払戻表を {券種: [{"h":[馬番...], "yen": 100円あたり払戻}]} に変換する。
    馬番の数と払戻額の数が一致しない場合はValueError(推測で埋めない)。"""
    if BeautifulSoup is None:
        raise RuntimeError("bs4が必要です")
    soup = BeautifulSoup(html, "html.parser")
    out: dict[str, list[dict]] = {}
    for tr in soup.select("table.Payout_Detail_Table tr"):
        cls = next((ROW_CLASS[c] for c in tr.get("class", []) if c in ROW_CLASS), None)
        if cls is None:
            continue
        result_td, payout_td = tr.find("td", class_="Result"), tr.find("td", class_="Payout")
        if result_td is None or payout_td is None:
            continue
        yens = _yen_list(payout_td)
        if cls in PAIR_TICKETS:
            groups = [[int(s.get_text(strip=True)) for s in ul.find_all("span") if s.get_text(strip=True).isdigit()]
                      for ul in result_td.find_all("ul")]
            groups = [g for g in groups if g]
        else:  # 単勝・複勝: 空spanを除いた馬番を1頭1エントリとする
            groups = [[int(s.get_text(strip=True))] for s in result_td.select("div > span")
                      if s.get_text(strip=True).isdigit()]
        if len(groups) != len(yens):
            raise ValueError(f"{cls}: 馬番グループ{len(groups)}件と払戻額{len(yens)}件が不一致")
        out[cls] = [{"h": g, "yen": y} for g, y in zip(groups, yens)]
    return out


def load_cache() -> dict:
    return json.loads(PAYOUT_CACHE_PATH.read_text(encoding="utf-8")) if PAYOUT_CACHE_PATH.exists() else {}


def save_cache(cache: dict) -> None:
    PAYOUT_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PAYOUT_CACHE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PAYOUT_CACHE_PATH)


def fetch_all(race_ids: list[str], fetch_fn, cache: dict, retry_errors: bool = False,
              save_every: int = 25, limit: int | None = None) -> dict:
    todo = [r for r in race_ids if r not in cache or (retry_errors and "error" in cache[r])]
    if limit is not None:
        todo = todo[:limit]
    done = 0
    for i, rid in enumerate(todo, 1):
        try:
            cache[rid] = parse_payouts(fetch_fn(RESULT_URL.format(race_id=rid)))
            if not cache[rid]:
                cache[rid] = {"error": "払戻表なし"}
        except Exception as e:  # noqa: BLE001 — 1件の失敗で全体を止めない(エラーとして記録)
            cache[rid] = {"error": f"{type(e).__name__}: {e}"[:200]}
        done += 1
        if i % save_every == 0:
            save_cache(cache)
            print(f"[fetch_payouts] {i}/{len(todo)} 件処理", flush=True)
    save_cache(cache)
    return cache


def test_race_ids_from_preds(tag: str = "pdca9") -> list[str]:
    c = json.loads((CACHE_DIR / f"preds_{tag}.json").read_text(encoding="utf-8"))
    models = c["scopes"]["全レース版"]["models"]
    name = next(k for k in models if k.startswith("①"))
    return sorted({r["race_id"] for w in models[name] for r in w["test"]})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-preds", action="store_true", help="予測キャッシュのTestレースの払戻を取得")
    ap.add_argument("--retry-errors", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        html = (CACHE_DIR / "sample_result.html").read_text(encoding="utf-8", errors="ignore")
        p = parse_payouts(html)
        assert p["tansho"] == [{"h": [9], "yen": 380}], p["tansho"]
        assert p["fukusho"] == [{"h": [9], "yen": 180}, {"h": [15], "yen": 190}, {"h": [14], "yen": 1180}], p["fukusho"]
        assert p["umaren"] == [{"h": [9, 15], "yen": 1110}], p["umaren"]
        assert p["wide"] == [{"h": [9, 15], "yen": 540}, {"h": [9, 14], "yen": 5480}, {"h": [14, 15], "yen": 8370}], p["wide"]
        print("parse_payouts: 実HTML(2025年菊花賞)の複勝3件・ワイド3件・馬連・単勝を正しく抽出")
        # 不一致は推測せずエラーにする
        bad = html.replace("180円<br />190円<br />1,180円", "180円<br />190円")
        try:
            parse_payouts(bad)
            raise SystemExit("不一致を検出できていない")
        except ValueError:
            print("parse_payouts: 馬番数と払戻額数の不一致はValueError(推測で埋めない)")
        # 増分保存・再開・エラー記録
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            PAYOUT_CACHE_PATH = Path(tmp) / "p.json"
            calls = []

            def fake(url):
                calls.append(url)
                if "BAD" in url:
                    raise RuntimeError("net")
                return html
            c = fetch_all(["R1", "BAD", "R2"], fake, {}, save_every=1)
            assert "error" in c["BAD"] and c["R1"]["fukusho"] and len(calls) == 3
            c2 = fetch_all(["R1", "BAD", "R2", "R3"], fake, load_cache())
            assert len(calls) == 4, "取得済み・エラー済みは再取得しない(R3のみ)"
            c3 = fetch_all(["BAD"], fake, load_cache(), retry_errors=True)
            assert len(calls) == 5
        print("fetch_all: 増分保存・再開(取得済みスキップ)・エラー記録・--retry-errorsを確認")
        print("fetch_payouts.py 自己テストすべてOK")
        sys.exit(0)
    if a.from_preds:
        from fetch_historical_results import netkeiba_fetch
        ids = test_race_ids_from_preds()
        print(f"[fetch_payouts] 対象{len(ids)}レース、取得済み{sum(1 for r in ids if r in load_cache())}", flush=True)
        fetch_all(ids, netkeiba_fetch, load_cache(), retry_errors=a.retry_errors, limit=a.limit)
        c = load_cache()
        ok = sum(1 for r in ids if r in c and "error" not in c[r])
        print(f"[fetch_payouts] 完了: 成功{ok}/{len(ids)}、エラー{sum(1 for r in ids if r in c and 'error' in c[r])}")
