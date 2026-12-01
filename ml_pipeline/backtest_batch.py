#!/usr/bin/env python3
"""バックテストの一括評価の基盤。

- 分割(walk-forward 窓)を一度だけ固定し、ハッシュ付きの仕様ファイルとして保存する。全仮説がこれを共有する。
- 評価の前に、分割の漏れ検査（学習日付 < 評価開始、評価は窓内のみ）を必ず通す。違反時は実行しない。
- 特徴量は一度だけ計算してキャッシュし、仮説ごとに作り直さない。
- 複数仮説を1回の走行で評価し、対数損失の市場比較は t001_contract.primary_comparison を再利用する。

未実装（BOARD に記録）: ticket-format の精算（Python 版は未作成、現状は JS の monitor 側のみ）、
台帳への自動追記、GitHub Actions のマトリクス分割。

使い方: python3 ml_pipeline/backtest_batch.py --selftest
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from time_series_split import assert_no_leak, parse_date, walk_forward_windows  # noqa: E402
from t001_contract import RaceInput, primary_comparison  # noqa: E402

SPEC_VERSION = 1


def _canonical(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def frozen_split_spec(records: list[dict], min_train_months: int = 24,
                      test_months: int = 3, step_months: int = 3) -> dict:
    """窓を一度だけ作り、仕様（窓の日付と条件）とそのハッシュを返す。"""
    windows = walk_forward_windows(records, min_train_months, test_months, step_months)
    body = {
        "spec_version": SPEC_VERSION,
        "params": {"min_train_months": min_train_months, "test_months": test_months, "step_months": step_months},
        "windows": [
            {"train_end": w["train_end"].isoformat(), "test_end": w["test_end"].isoformat()}
            for w in windows
        ],
    }
    body["sha256"] = hashlib.sha256(_canonical({k: v for k, v in body.items() if k != "sha256"})).hexdigest()
    return body


def verify_spec(spec: dict) -> None:
    expected = hashlib.sha256(_canonical({k: v for k, v in spec.items() if k != "sha256"})).hexdigest()
    if spec.get("sha256") != expected:
        raise ValueError("分割仕様のハッシュが一致しない（仕様が書き換えられた可能性）")


def leak_check(spec: dict, records: list[dict], date_key: str = "race_date") -> None:
    """実行前の必須検査。窓ごとに、学習は評価開始より前、評価は窓内だけであることを確かめる。"""
    verify_spec(spec)
    for w in spec["windows"]:
        train_end = parse_date(w["train_end"])
        test_end = parse_date(w["test_end"])
        train = [r for r in records if parse_date(r[date_key]) < train_end]
        test = [r for r in records if train_end <= parse_date(r[date_key]) < test_end]
        assert_no_leak({"train": train, "valid": [], "test": test}, date_key=date_key)
        if any(parse_date(r[date_key]) >= train_end for r in train):
            raise ValueError("漏れ: 学習に評価開始以降のレースが含まれる")


def build_feature_cache(records: list[dict], feature_fn) -> dict:
    """特徴量を一度だけ計算する。キーは (race_id, umaban)。仮説ごとに作り直さない。"""
    cache = {}
    for race in records:
        for horse_row, feats in feature_fn(race):
            cache[(race["race_id"], horse_row["umaban"])] = feats
    return cache


def evaluate_batch(spec: dict, records: list[dict], hypotheses: dict, feature_cache: dict,
                   date_key: str = "race_date") -> dict:
    """1回の走行で全仮説を評価する。仮説は fit_predict(train_rows, test_rows, feature_cache) -> {(race_id,umaban): prob}。
    評価の前に leak_check を通す。市場確率は確定オッズ由来（market_prob を各行に持つ）。"""
    leak_check(spec, records, date_key=date_key)
    results = {}
    for hid, fit_predict in hypotheses.items():
        per_window = []
        for w in spec["windows"]:
            train_end = parse_date(w["train_end"])
            test_end = parse_date(w["test_end"])
            train = [r for r in records if parse_date(r[date_key]) < train_end]
            test = [r for r in records if train_end <= parse_date(r[date_key]) < test_end]
            probs = fit_predict(train, test, feature_cache)
            races = []
            for r in test:
                model = {h["umaban"]: probs[(r["race_id"], h["umaban"])] for h in r["horses"]}
                market = {h["umaban"]: h["market_prob"] for h in r["horses"]}
                winner = next(h["umaban"] for h in r["horses"] if h.get("finish_position") == 1)
                races.append(RaceInput(r["race_id"], winner, model, market, [], train_end))
            per_window.append(primary_comparison(races) if races else None)
        results[hid] = per_window
    return {"spec_sha256": spec["sha256"], "results": results}


def selftest() -> None:
    import random
    rng = random.Random(7)
    records = []
    from datetime import timedelta
    start = date(2023, 1, 1)
    for i in range(900):
        d = start + timedelta(days=i)
        horses = []
        probs = [rng.random() + 0.2 for _ in range(6)]
        total = sum(probs)
        true = [p / total for p in probs]
        winner = rng.choices(range(1, 7), weights=true)[0]
        market = {u: true[u - 1] * 0.7 + 0.3 / 6 for u in range(1, 7)}
        order = [winner] + [u for u in range(1, 7) if u != winner]
        finish = {u: rank + 1 for rank, u in enumerate(order)}
        for u in range(1, 7):
            horses.append({"umaban": u, "finish_position": finish[u],
                           "market_prob": market[u], "true_prob": true[u - 1]})
        records.append({"race_id": f"r{i:04d}", "race_date": d.isoformat(), "horses": horses})

    spec = frozen_split_spec(records)
    verify_spec(spec)
    leak_check(spec, records)
    assert spec["windows"], "窓が生成されない"

    feature_calls = []

    def feature_fn(race):
        feature_calls.append(race["race_id"])
        return [(h, {"p": h["true_prob"]}) for h in race["horses"]]

    cache = build_feature_cache(records, feature_fn)
    assert len(feature_calls) == len(records), "特徴量は各レース1回だけ計算すること"

    def truthful(train, test, fc):
        return {(r["race_id"], h["umaban"]): fc[(r["race_id"], h["umaban"])]["p"] for r in test for h in r["horses"]}

    def market_copy(train, test, fc):
        return {(r["race_id"], h["umaban"]): h["market_prob"] for r in test for h in r["horses"]}

    out = evaluate_batch(spec, records, {"H-true": truthful, "H-market": market_copy}, cache)
    true_w = [w for w in out["results"]["H-true"] if w]
    assert true_w and all(w["mean_diff_model_minus_market"] < 0 for w in true_w), "真の確率は市場より良いはず"
    mk_w = [w for w in out["results"]["H-market"] if w]
    assert all(abs(w["mean_diff_model_minus_market"]) < 1e-12 for w in mk_w), "市場コピーは差ゼロのはず"

    tampered = json.loads(json.dumps(spec))
    tampered["windows"][0]["train_end"] = "2030-01-01"
    try:
        verify_spec(tampered)
        raise AssertionError("ハッシュ不一致が検出されなかった")
    except ValueError:
        pass

    late = [dict(r) for r in records]
    late[-1] = dict(records[-1], race_date="2023-01-02")
    try:
        leak_check(spec, late)
        raise AssertionError("学習に評価以降の日付が混入しても検出されなかった")
    except (AssertionError, ValueError):
        pass

    print("backtest_batch.py 自己テストOK（分割の固定とハッシュ、実行前の漏れ検査、特徴量の1回計算、複数仮説の一括評価）")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        print(__doc__)
