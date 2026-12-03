#!/usr/bin/env python3
"""別プロセスで予測器を動かすワーカー（F3: クロージャ経由の採点元アクセスの遮断）。

親（isolated_predictor.py）から JSON の1行を受け取り、予測器を呼び、JSON の1行で返して終了する。
このプロセスには親の records・採点データが存在しない（予測器は module:function で新規に読み込む）。
返り値の型検査（dict そのもの・キー (str, int)・値 int/float で有限）は、JSON 化の前にここで行う
（JSON を経由すると派生型が素の型に変換され、親側の検査を迂回できるため）。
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
FILE_BYTES = 64 * 1024 ** 2  # stderr 等へ書けるファイルサイズの上限


def _restrict_open(extra_path: str | None) -> None:
    """予測器のファイル入出力を許可パスに限る（DEFINITION_INTEGRITY: 外部設定の読み取りを遮断）。
    許可: 予測器のディレクトリ（extra_path）・カレント（空の作業ディレクトリ）・Python の接頭辞（標準ライブラリ）。
    それ以外への open()・io.open()・os.open() は PermissionError。既に開いたファイル記述子（int）は通す。
    限界: C 拡張や os.read 等の低水準の経路は本関数では閉じない（ファイルシステム隔離＝tmpfs と併用して閉じる）。"""
    import builtins
    import io
    import os as _os
    roots = [Path(sys.base_prefix).resolve(), Path(sys.prefix).resolve(), Path.cwd().resolve()]
    if extra_path:
        roots.append(Path(extra_path).resolve())

    def allowed(path) -> bool:
        try:
            p = Path(_os.fspath(path)).resolve()
        except (TypeError, ValueError, OSError):
            return False
        return any(p == r or r in p.parents for r in roots)

    real_open = builtins.open

    def guarded_open(file, *a, **k):
        if isinstance(file, int) or allowed(file):
            return real_open(file, *a, **k)
        raise PermissionError(f"予測器のファイル入出力は許可パスのみ: {file!r}")

    builtins.open = guarded_open
    io.open = guarded_open
    real_os_open = _os.open

    def guarded_os_open(path, flags, mode=0o777, *, dir_fd=None):
        # dir_fd 指定時の相対パスは、そのディレクトリ fd の実パス（/proc/self/fd の解決）を基点に絶対化して検査する
        # （第6ラウンド FAIL3）。解決できなければ拒否（fail closed）。
        if dir_fd is None:
            target = path
        else:
            try:
                base = _os.readlink(f"/proc/self/fd/{int(dir_fd)}")
                target = _os.path.join(base, _os.fsdecode(_os.fspath(path)))
            except (OSError, TypeError, ValueError):
                raise PermissionError(f"dir_fd の実パスを解決できない（拒否）: {path!r}")
        if not allowed(target):
            raise PermissionError(f"予測器のファイル入出力は許可パスのみ: {target!r}")
        return real_os_open(path, flags, mode, dir_fd=dir_fd)

    _os.open = guarded_os_open


def _load(spec: str, extra_path: str | None):
    module_name, _, func_name = spec.partition(":")
    if not module_name or not func_name:
        raise SystemExit(f"予測器の指定が不正（module:function）: {spec!r}")
    _restrict_open(extra_path)  # モジュールの import より前に適用（import 時の外部読み取りも遮断）
    # 予測器の import 経路は extra_path（と標準ライブラリ）のみ。リポジトリのモジュールは届かない（依存閉包の前提）。
    if extra_path:
        sys.path.insert(0, extra_path)
    return getattr(importlib.import_module(module_name), func_name)


def _validate(out):
    """JSON 化の前の厳密型検査。不正なら理由の文字列、正常なら None。"""
    if type(out) is not dict:
        return f"dict そのものでない返り値 {type(out).__name__}"
    for key, value in out.items():
        if not (type(key) is tuple and len(key) == 2 and type(key[0]) is str and type(key[1]) is int):
            return f"キーの型が不正（(str, int) のみ） {key!r}"
        if type(value) not in (int, float) or value != value or value in (float("inf"), float("-inf")):
            return f"値の型または有限性が不正 {key!r} -> {value!r}"
    return None


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print("usage: isolated_worker.py module:function [extra_path]", file=sys.stderr)
        return 2
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_BYTES, FILE_BYTES))
    try:
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
    except (ValueError, OSError):
        pass
    fn = _load(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else None)
    line = sys.stdin.readline()
    payload = json.loads(line)
    cache = {(k[0], k[1]): v for k, v in payload["cache"]}
    out = fn(payload["train"], payload["test_inputs"], cache)
    reason = _validate(out)
    if reason:
        print(json.dumps({"error": reason}), flush=True)
        return 0
    print(json.dumps({"out": [[list(k), v] for k, v in out.items()]}, allow_nan=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
