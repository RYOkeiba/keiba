#!/usr/bin/env python3
"""予測器を別プロセスで動かす層（T-026 F3: クロージャ経由で採点元に届く経路の遮断）。

make_isolated_predictor("module:function") は、backtest_batch.evaluate_batch にそのまま渡せる
fit_predict(train, test_inputs, cache) を返す。予測器は新規プロセス（python -I）で読み込まれ、
親の records・採点データ・クロージャは存在しない。受け渡しは JSON の行のみ。
- タイムアウト（1呼び出し）と、ワーカー側の CPU・メモリ上限を付ける。
- 返り値の型（キーの (str, int)、確率の型）は、親の evaluate_batch が厳密に検査する（JSON は型を保つ）。
限界: ファイルシステム・ネットワークは遮断しない。OS 側のサンドボックス（入力だけをマウントしたコンテナ等）が別途必要。

使い方: python3 ml_pipeline/isolated_predictor.py --selftest
"""
from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import tempfile
from pathlib import Path

WORKER = Path(__file__).resolve().parent / "isolated_worker.py"
DEFAULT_TIMEOUT = 120.0


class IsolatedPredictorError(RuntimeError):
    pass


class IsolatedPredictor:
    def __init__(self, spec: str, extra_path: str | None = None, timeout: float = DEFAULT_TIMEOUT):
        self.spec, self.timeout = spec, timeout
        self._cwd = tempfile.mkdtemp(prefix="isolated_predictor_")  # 空のカレント（親の作業ツリーを見せない）
        cmd = [sys.executable, "-I", str(WORKER), spec] + ([extra_path] if extra_path else [])
        self._stderr = tempfile.TemporaryFile()
        self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._stderr,
                                      cwd=self._cwd, env={"PYTHONHASHSEED": "0"}, text=True, bufsize=1)

    def __call__(self, train, test_inputs, cache):
        payload = {"train": train, "test_inputs": test_inputs,
                   "cache": [[list(k), v] for k, v in cache.items()]}
        try:
            self._proc.stdin.write(json.dumps(payload, allow_nan=False) + "\n")
            self._proc.stdin.flush()
        except (BrokenPipeError, ValueError) as exc:
            raise IsolatedPredictorError(f"ワーカーへの送信に失敗: {exc}; {self._stderr_tail()}") from exc
        ready, _, _ = select.select([self._proc.stdout], [], [], self.timeout)
        if not ready:
            self.close()
            raise TimeoutError(f"予測器が {self.timeout} 秒で応答しない: {self.spec}")
        line = self._proc.stdout.readline()
        if not line:
            raise IsolatedPredictorError(f"ワーカーが終了した（返り値なし）: {self._stderr_tail()}")
        reply = json.loads(line)
        if "error" in reply:
            raise IsolatedPredictorError(reply["error"])
        return {(tuple(k) if isinstance(k, list) else k): v for k, v in reply["out"]}

    def _stderr_tail(self) -> str:
        self._stderr.seek(0)
        return self._stderr.read().decode("utf-8", "replace")[-400:]

    def close(self) -> None:
        if self._proc.poll() is None:
            self._proc.kill()
        self._proc.wait()
        self._stderr.close()


def make_isolated_predictor(spec: str, extra_path: str | None = None, timeout: float = DEFAULT_TIMEOUT):
    return IsolatedPredictor(spec, extra_path, timeout)


def selftest() -> None:
    if not __debug__:
        raise SystemExit("selftest は python -O（assert 無効）では実行できない。通常の python で実行すること")
    import __main__
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import backtest_batch as bb
    from datetime import date, timedelta
    import random

    tmp = Path(tempfile.mkdtemp(prefix="isolated_selftest_"))
    (tmp / "iso_pred_mod.py").write_text('''
import time
def market(train, test_inputs, cache):
    return {(r["race_id"], h["umaban"]): cache[(r["race_id"], h["umaban"])]["q"]
            for r in test_inputs for h in r["horses"]}
def peek(train, test_inputs, cache):
    import __main__
    p = 0.9 if hasattr(__main__, "SECRET_RECORDS") else 0.5   # 親のメモリが見えるなら 0.9
    return {(r["race_id"], h["umaban"]): p / len(r["horses"]) for r in test_inputs for h in r["horses"]}
def slow(train, test_inputs, cache):
    time.sleep(5)
    return {}
def boom(train, test_inputs, cache):
    raise ValueError("探索中の失敗")
def not_dict(train, test_inputs, cache):
    return [1, 2, 3]
''', encoding="utf-8")

    rng = random.Random(3)
    records = []
    for i in range(900):
        d = date(2023, 1, 1) + timedelta(days=i)
        q = [rng.random() + 0.2 for _ in range(6)]
        t = sum(q)
        q = [x / t for x in q]
        w = rng.choices(range(1, 7), weights=q)[0]
        order = [w] + [u for u in range(1, 7) if u != w]
        fin = {u: k + 1 for k, u in enumerate(order)}
        records.append({"race_id": f"r{i:04d}", "race_date": d.isoformat(),
                        "decision_time": d.isoformat() + "T09:00:00+09:00",
                        "post_time": d.isoformat() + "T15:30:00+09:00",
                        "horses": [{"umaban": u, "finish_position": fin[u], "market_prob": q[u - 1]} for u in range(1, 7)]})
    lookup = {r["race_id"]: {h["umaban"]: h["market_prob"] for h in r["horses"]} for r in records}

    def features(view):
        return [(h, {"q": lookup[view["race_id"]][h["umaban"]], "source": "snapshot",
                     "fetched_at": (bb._utc(f"{view['race_date']}T09:00:00+09:00") - __import__("datetime").timedelta(minutes=1)).isoformat()})
                for h in view["horses"]]

    spec = bb.frozen_split_spec(records, allowed_features={"snapshot": ["q"]})
    cache = bb.build_feature_cache(records, features)

    def run(pred):
        return bb.evaluate_batch(spec, records, {"p": pred}, cache, expected_sha256=spec["sha256"],
                                 correction_method="none", lockbox_start="2099-01-01", ledger_path=None)

    # 1. 別プロセス版と同内容の同一プロセス版の結果が一致（健全性）
    def inproc_market(train, test_inputs, c):
        return {(r["race_id"], h["umaban"]): c[(r["race_id"], h["umaban"])]["q"]
                for r in test_inputs for h in r["horses"]}
    iso = make_isolated_predictor("iso_pred_mod:market", extra_path=str(tmp))
    try:
        a, b = run(inproc_market), run(iso)
    finally:
        iso.close()
    da = [(w["n_races"], (w["stats"] or {}).get("mean_diff_model_minus_market")) for w in a["results"]["p"]]
    db = [(w["n_races"], (w["stats"] or {}).get("mean_diff_model_minus_market")) for w in b["results"]["p"]]
    assert da == db, f"別プロセス版と同一プロセス版の結果が不一致: {da} {db}"

    # 2. 親のメモリ（クロージャ・グローバル）が見えない
    __main__.SECRET_RECORDS = records
    try:
        iso = make_isolated_predictor("iso_pred_mod:peek", extra_path=str(tmp))
        try:
            out = iso([], [{"race_id": "x", "race_date": "2023-01-01", "horses": [{"umaban": 1}, {"umaban": 2}]}], {})
        finally:
            iso.close()
    finally:
        del __main__.SECRET_RECORDS
    assert all(abs(v - 0.25) < 1e-12 for v in out.values()), f"親のメモリが予測器から見えた: {out}"

    # 3. タイムアウト・例外・dict でない返り値は、IsolatedPredictorError / TimeoutError で止まる
    iso = make_isolated_predictor("iso_pred_mod:slow", extra_path=str(tmp), timeout=1.0)
    try:
        iso([], [], {})
        raise AssertionError("タイムアウトが起きなかった")
    except TimeoutError:
        pass
    finally:
        iso.close()
    iso = make_isolated_predictor("iso_pred_mod:boom", extra_path=str(tmp))
    try:
        iso([], [], {})
        raise AssertionError("予測器の例外が伝わらなかった")
    except IsolatedPredictorError as exc:
        assert "探索中の失敗" in str(exc), exc
    finally:
        iso.close()
    iso = make_isolated_predictor("iso_pred_mod:not_dict", extra_path=str(tmp))
    try:
        iso([], [], {})
        raise AssertionError("dict でない返り値が通った")
    except IsolatedPredictorError as exc:
        assert "dict でない" in str(exc), exc
    finally:
        iso.close()
    print("isolated_predictor.py 自己テストOK（同一プロセス版と結果一致、親メモリ非可視、タイムアウト・例外・不正な返り値の停止）")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        print(__doc__)
