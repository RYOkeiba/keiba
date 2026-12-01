#!/usr/bin/env python3
"""初回の暫定バックテスト（T-022/T-025 の準備）。結果は「暫定・未検証」。

- 入力: Release alpha-factory-data-v1 の historical_races.json（G1〜G3 の平地のみを使う）。
- 市場確率: 確定オッズ（odds）の逆数を正規化したもの。完了基準の比較対象。
- 仮説: H-MKT（市場コピー、差ゼロの健全性確認）、H-CAL-POW（市場確率のべき乗較正、α を学習期間で推定）。
- 時刻: データに発走時刻・取得時刻が無いため、発走直前の仮置き値を使う（decision 14:30、post 15:00、fetched 14:00、JST）。
  確定オッズが発走前に実際に取得可能かは、このデータでは検証できない（仮定。結果の解釈に必ず付記する）。
- backtest_batch の第4ラウンド版が前提（post_time 必須、cache 再検証、Lockbox 境界必須）。
- 結果は仮説の採否判定に使わない（gate: 独立検証の合格まで）。

使い方: python3 ml_pipeline/run_provisional_backtest.py --input <historical_races.json> --expected-sha256 <分割仕様の期待ハッシュ> [--out <dir>]
        初回は --print-spec で分割仕様のハッシュを表示し、別の場所（BOARD）に固定してから実行する。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import backtest_batch as bb  # noqa: E402

GRADES = ("G1", "G2", "G3")
FETCHED, DECISION, POST = "T14:00:00+09:00", "T14:30:00+09:00", "T15:00:00+09:00"
LOCKBOX_START = "2026-01-01"  # 2025 年末までのデータより後。評価窓は含まない。


def load_records(path: str) -> list[dict]:
    data = json.load(open(path, encoding="utf-8"))
    records = []
    for race in data.values():
        if race.get("grade") not in GRADES:
            continue
        horses = [h for h in race["horses"]
                  if h.get("odds") and h["odds"] > 0 and isinstance(h.get("finish_position"), int)]
        if len(horses) < 5 or not any(h["finish_position"] == 1 for h in horses):
            continue
        inv = {h["umaban"]: 1.0 / h["odds"] for h in horses}
        total = sum(inv.values())
        day = race["race_date"]
        records.append({
            "race_id": race["race_id"], "race_date": day,
            "decision_time": day + DECISION, "post_time": day + POST,
            "horses": [{"umaban": h["umaban"], "finish_position": h["finish_position"],
                        "market_prob": inv[h["umaban"]] / total} for h in horses]})
    records.sort(key=lambda r: (r["race_date"], r["race_id"]))
    return records


def feature_fn(view_lookup):
    def fn(view):
        horses = view_lookup[view["race_id"]]
        return [(h, {"q": h["market_prob"], "fetched_at": view["race_date"] + FETCHED}) for h in horses]
    return fn


def _powered(qs: list[float], alpha: float) -> list[float]:
    w = [q ** alpha for q in qs]
    s = sum(w)
    return [x / s for x in w]


def fit_alpha(train: list[dict]) -> float:
    best, best_loss = 1.0, float("inf")
    for i in range(70, 131):  # α = 0.70 … 1.30
        alpha = i / 100
        loss = 0.0
        for r in train:
            qs = [h["market_prob"] for h in r["horses"]]
            ps = _powered(qs, alpha)
            winner = next(i for i, h in enumerate(r["horses"]) if h["finish_position"] == 1)
            loss -= math.log(max(ps[winner], 1e-12))
        if loss < best_loss:
            best, best_loss = alpha, loss
    return best


def h_market(train, test_inputs, fc):
    return {(r["race_id"], h["umaban"]): fc[(r["race_id"], h["umaban"])]["q"]
            for r in test_inputs for h in r["horses"]}


def h_cal_pow(train, test_inputs, fc):
    alpha = fit_alpha(train)
    out = {}
    for r in test_inputs:
        qs = [fc[(r["race_id"], h["umaban"])]["q"] for h in r["horses"]]
        for h, p in zip(r["horses"], _powered(qs, alpha)):
            out[(r["race_id"], h["umaban"])] = p
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--expected-sha256")
    ap.add_argument("--print-spec", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--ledger")
    args = ap.parse_args()
    records = load_records(args.input)
    spec = bb.frozen_split_spec(records)
    if args.print_spec:
        print(json.dumps({"n_races": len(records), "windows": len(spec["windows"]),
                          "spec_sha256": spec["sha256"], "data_fingerprint": spec["data_fingerprint"]},
                         ensure_ascii=False))
        return 0
    if not args.expected_sha256:
        print("--expected-sha256 が必要（--print-spec の値を別途固定してから渡す）", file=sys.stderr)
        return 2
    lookup = {r["race_id"]: r["horses"] for r in records}
    cache = bb.build_feature_cache(records, feature_fn(lookup))
    out = bb.evaluate_batch(spec, records, {"H-MKT": h_market, "H-CAL-POW": h_cal_pow}, cache,
                            expected_sha256=args.expected_sha256, correction_method="none",
                            lockbox_start=LOCKBOX_START,
                            ledger_path=Path(args.ledger) if args.ledger else bb.LEDGER_PATH)
    out["status"] = "暫定・未検証（独立検証の合格前。仮説の採否判定に使わない）"
    out["assumptions"] = ["時刻は仮置き（fetched 14:00 / decision 14:30 / post 15:00 JST）",
                          "確定オッズが発走前に取得可能かは未検証", "対象 G1〜G3 の平地のみ（学習も同じ集合）",
                          "多重比較の補正は未適用（候補表示のみ）"]
    text = json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True, default=str)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
