#!/usr/bin/env python3
"""別プロセスで予測器を動かすワーカー（F3: クロージャ経由の採点元アクセスの遮断）。

親（isolated_predictor.py）から JSON の行を受け取り、予測器を呼び、JSON の行で返す。
このプロセスには親の records・採点データが存在しない（予測器は module:function で新規に読み込む）。
限界: ファイルシステム・ネットワークは遮断しない。OS 側のサンドボックスが別途必要。
"""
from __future__ import annotations

import importlib
import json
import resource
import sys
from pathlib import Path

CPU_SECONDS = 600
MEMORY_BYTES = 4 * 1024 ** 3


def _load(spec: str, extra_path: str | None):
    module_name, _, func_name = spec.partition(":")
    if not module_name or not func_name:
        raise SystemExit(f"予測器の指定が不正（module:function）: {spec!r}")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    if extra_path:
        sys.path.insert(0, extra_path)
    return getattr(importlib.import_module(module_name), func_name)


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print("usage: isolated_worker.py module:function [extra_path]", file=sys.stderr)
        return 2
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    try:
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
    except (ValueError, OSError):
        pass
    fn = _load(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else None)
    for line in sys.stdin:
        payload = json.loads(line)
        cache = {(k[0], k[1]): v for k, v in payload["cache"]}
        out = fn(payload["train"], payload["test_inputs"], cache)
        if not isinstance(out, dict):
            print(json.dumps({"error": f"dict でない返り値 {type(out).__name__}"}), flush=True)
            continue
        # キー・値の型は JSON でそのまま運ぶ（親が型を厳密に検査する）。
        print(json.dumps({"out": [[list(k) if isinstance(k, tuple) else k, v] for k, v in out.items()]},
                         allow_nan=True), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
