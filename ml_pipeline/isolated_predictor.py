#!/usr/bin/env python3
"""予測器を別プロセスで動かす層（T-026 F3: クロージャ経由で採点元に届く経路の遮断）。

make_isolated_predictor("module:function") は、backtest_batch.evaluate_batch にそのまま渡せる
fit_predict(train, test_inputs, cache) を返す。予測器は1呼び出しごとに新規プロセス（python -I）で読み込まれ、
親の records・採点データ・クロージャは存在しない。呼び出し間で状態は残らない。受け渡しは JSON の1行のみ。
- 期限（timeout）つきで読み取り、超過・不正出力・出力上限超過・異常終了では、プロセスグループごと強制終了する。
- ワーカー側で CPU・メモリ・ファイルサイズの上限を設ける。作業ディレクトリは呼び出しごとに作り、終了時に削除する。
- 返り値の型検査はワーカーが JSON 化の前に行い、親の evaluate_batch も再検査する。
限界: ファイルシステム・ネットワークは遮断しない。OS 側のサンドボックス（入力だけをマウントしたコンテナ等）が別途必要。

使い方: python3 ml_pipeline/isolated_predictor.py --selftest
"""
from __future__ import annotations

import json
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

WORKER = Path(__file__).resolve().parent / "isolated_worker.py"
DEFAULT_TIMEOUT = 120.0
MAX_REPLY_BYTES = 64 * 1024 ** 2


class IsolatedPredictorError(RuntimeError):
    pass


def _no_duplicates(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("重複したキー")
    return dict(pairs)


def _reject_constant(name):
    raise ValueError(f"非 JSON 定数 {name}")


def _parse_reply(raw: bytes) -> dict:
    """ワーカーの出力を厳密に解釈する（UTF-8・JSON・応答スキーマ）。不正は全て IsolatedPredictorError。"""
    try:
        text = raw.decode("utf-8")  # 不正な UTF-8 は置換せず拒否
        if not text.endswith("\n") or text.count("\n") != 1:
            raise ValueError("出力が JSON の1行でない")
        reply = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_reject_constant)
        if type(reply) is not dict or set(reply) not in ({"out"}, {"error"}):
            raise ValueError("応答スキーマが不正（out または error のみ）")
        if "error" in reply:
            if type(reply["error"]) is not str:
                raise ValueError("error が文字列でない")
            raise IsolatedPredictorError(reply["error"])
        out = {}
        if type(reply["out"]) is not list:
            raise ValueError("out がリストでない")
        for item in reply["out"]:
            if type(item) is not list or len(item) != 2 or type(item[0]) is not list or len(item[0]) != 2:
                raise ValueError("out の要素が [[race_id, umaban], 値] の形でない")
            (rid, umaban), value = item
            if type(rid) is not str or type(umaban) is not int or type(value) not in (int, float):
                raise ValueError(f"out の要素の型が不正 {item!r}")
            if (rid, umaban) in out:
                raise ValueError("重複したキー")
            out[(rid, umaban)] = value
        return out
    except IsolatedPredictorError:
        raise
    except (ValueError, RecursionError, UnicodeDecodeError, TypeError) as exc:
        raise IsolatedPredictorError(f"ワーカーの出力が不正: {type(exc).__name__}: {exc}") from exc


def _pin_code(src: str) -> str:
    """予測器のコードを、一時ディレクトリへ読み取り専用でコピーし、コピーの閉包 SHA が元と一致することを確かめる。
    以後の定義照合・実行はこのコピーに対して行う（照合後に元ファイルを差し替えても実行内容は変わらない）。
    限界: 同じ権限の root は権限ビットを変えられる。照合済みコピーであることは SHA の一致で担保する。"""
    tmp = tempfile.mkdtemp(prefix="pinned_predictor_")
    dst = os.path.join(tmp, "code")
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    if _tree_digest(src) != _tree_digest(dst):  # 閉包検査（import 等）は定義計算の時点で行う
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError("予測器コードの固定コピーが元と一致しない（拒否）")
    for root, dirs, files in os.walk(dst, topdown=False):
        for f in files:
            os.chmod(os.path.join(root, f), 0o444)
        for d in dirs:
            os.chmod(os.path.join(root, d), 0o555)
    os.chmod(dst, 0o555)
    return dst


def _tree_digest(root: str) -> str:
    """ファイル名と内容だけの SHA（__pycache__ と .pyc を除く）。閉包検査は行わない（一致確認用）。"""
    import hashlib
    rootp = Path(root)
    digest = hashlib.sha256()
    for f in sorted(p for p in rootp.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"):
        digest.update(str(f.relative_to(rootp)).encode("utf-8") + b"\0" + hashlib.sha256(f.read_bytes()).digest())
    return digest.hexdigest()


def _unpin_code(tmp: str) -> None:
    for root, dirs, files in os.walk(tmp):
        for d in dirs + [root]:
            try:
                os.chmod(os.path.join(root, d) if d != root else root, 0o755)
            except OSError:
                pass
    shutil.rmtree(tmp, ignore_errors=True)


class IsolatedPredictor:
    def __init__(self, spec: str, extra_path: str | None = None, timeout: float = DEFAULT_TIMEOUT,
                 max_reply_bytes: int = MAX_REPLY_BYTES, network: bool = False, hidden_paths=()):
        """network=False のとき、ワーカーを新しいネットワーク名前空間（unshare -n）で起動し、外部通信を遮断する。
        unshare が使えない環境では、無言で通信を許すのではなく RuntimeError で止める。"""
        self.spec, self.timeout, self.max_reply_bytes = spec, timeout, max_reply_bytes
        # 予測器のコードは、定義の照合（SHA）と同じ内容の読み取り専用コピーに固定してから使う（第6ラウンド FAIL3）。
        # 照合済みの内容と実行される内容を一致させ、照合後の差し替えを作れない形にする。
        self.extra_path = _pin_code(extra_path) if extra_path else None
        if self.extra_path:
            import weakref
            weakref.finalize(self, _unpin_code, os.path.dirname(self.extra_path))
        self.network = network
        if type(hidden_paths) not in (list, tuple) or any(type(x) is not str or not x for x in hidden_paths):
            raise ValueError("hidden_paths は空でない文字列の一覧に限る")
        self.hidden_paths = tuple(os.path.abspath(x) for x in hidden_paths)
        if (not network or self.hidden_paths) and shutil.which("unshare") is None:
            raise RuntimeError("隔離には unshare が必要（無い環境では fail closed で止める）")
        for x in self.hidden_paths:
            if not os.path.isdir(x):
                raise ValueError(f"隠す対象のディレクトリが無い: {x}")
        self.last_pid: int | None = None
        self.last_cwd: str | None = None

    def _isolate(self, cmd):
        """ネットワーク遮断（unshare -n）と、ファイルシステム隔離（隠すディレクトリを空の tmpfs で覆う、private 伝播）。
        どちらも失敗した場合（mount 不可など）はワーカーが起動せず、プロセスは exit 97 で終わる（fail closed）。"""
        if self.network and not self.hidden_paths:
            return cmd
        flags = ["unshare", "-m", "--propagation", "private"] + ([] if self.network else ["-n"])
        if not self.hidden_paths:
            return flags + cmd
        script = ('while [ "$1" != "--" ]; do mount -t tmpfs tmpfs "$1" || exit 97; shift; done; '
                  'shift; exec "$@"')
        return flags + ["sh", "-c", script, "sh"] + list(self.hidden_paths) + ["--"] + cmd

    def __call__(self, train, test_inputs, cache):
        data = (json.dumps({"train": train, "test_inputs": test_inputs,
                            "cache": [[list(k), v] for k, v in cache.items()]}, allow_nan=False) + "\n").encode("utf-8")
        cwd = tempfile.mkdtemp(prefix="isolated_predictor_")  # 空のカレント。呼び出しごとに作り、終了時に削除
        errfile = tempfile.TemporaryFile()
        # -I は PYTHON* 環境変数（PYTHONHASHSEED）を無視するため使わない。-s（ユーザー site 無し）-P（cwd を path に入れない）-B を使い、
        # 環境変数は PYTHONHASHSEED=0 のみを渡す（子プロセス間で文字列ハッシュの順序を一致させる）。
        cmd = [sys.executable, "-s", "-P", "-B", str(WORKER), self.spec] + ([self.extra_path] if self.extra_path else [])
        cmd = self._isolate(cmd)
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errfile, cwd=cwd,
                                env={"PYTHONHASHSEED": "0"}, start_new_session=True)
        self.last_pid, self.last_cwd = proc.pid, cwd
        try:
            def write():
                try:
                    proc.stdin.write(data)
                    proc.stdin.close()
                except (BrokenPipeError, OSError, ValueError):
                    pass
            threading.Thread(target=write, daemon=True).start()
            deadline = time.monotonic() + self.timeout
            buf = bytearray()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"予測器が {self.timeout} 秒で完了しない: {self.spec}")
                ready, _, _ = select.select([proc.stdout], [], [], remaining)
                if not ready:
                    continue
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    break
                buf += chunk
                if len(buf) > self.max_reply_bytes:
                    raise IsolatedPredictorError(f"出力が上限 {self.max_reply_bytes} バイトを超えた: {self.spec}")
            try:
                proc.wait(timeout=max(deadline - time.monotonic(), 0.1))
            except subprocess.TimeoutExpired as exc:
                raise TimeoutError(f"予測器が出力後も終了しない: {self.spec}") from exc
            if proc.returncode != 0:  # 正常な JSON を返しても、異常終了なら成功扱いにしない
                raise IsolatedPredictorError(f"ワーカーが異常終了 exit={proc.returncode}: {self._tail(errfile)}")
            return _parse_reply(bytes(buf))
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)  # プロセスグループごと終了（子の子も残さない）
            except (ProcessLookupError, PermissionError):
                pass
            proc.wait()
            for stream in (proc.stdout, proc.stdin):
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass
            errfile.close()
            shutil.rmtree(cwd, ignore_errors=True)

    @staticmethod
    def _tail(errfile) -> str:
        errfile.seek(0)
        return errfile.read().decode("utf-8", "replace")[-400:]

    def close(self) -> None:  # 互換用。1呼び出しごとに完結するため、後始末は不要
        return None


def module_closure_sha(extra_path: str) -> str:
    """予測器の依存閉包の SHA（DEFINITION_INTEGRITY）。
    - extra_path 配下の全ファイル（拡張子によらず。重み・設定・データを含む。__pycache__ と .pyc は除く）と、ワーカー本体。
    - 予測器の import 経路は extra_path と標準ライブラリのみ（ワーカーはリポジトリのディレクトリを sys.path に入れない）。
    - .py は静的に検査する: 許可外の import、importlib、__import__・exec・eval・compile を含むものは拒否する。
    限界: extra_path の外のファイルを open() で読む経路は本関数では閉じない。外部ファイルは隠蔽（hidden_paths）で
    遮断することが前提（本番経路では隠すパスを必須にしている）。動的な属性参照の追跡も静的検査の範囲外。"""
    import ast
    import hashlib
    import sys as _sys
    root = Path(extra_path)
    all_files = sorted(f for f in root.rglob("*") if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc")
    py_files = [f for f in all_files if f.suffix == ".py"]
    if not py_files:
        raise ValueError(f"予測器のコードが見つからない: {extra_path}")
    local = {f.stem for f in py_files}
    stdlib = set(getattr(_sys, "stdlib_module_names", ()))
    digest = hashlib.sha256()
    for f in all_files:
        data = f.read_bytes()
        if f.suffix == ".py":
            _scan_py(ast, f, data, stdlib, local)
        digest.update(str(f.relative_to(root)).encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    digest.update(b"worker:" + hashlib.sha256(WORKER.read_bytes()).digest())
    return digest.hexdigest()


def _scan_py(ast, f, data, stdlib, local):
    tree = ast.parse(data, filename=str(f))
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names = [node.module.split(".")[0]]
        elif isinstance(node, ast.ImportFrom) and node.level:
            raise ValueError(f"予測器に相対 import がある（依存が閉じない）: {f.name}")
        for n in names:
            if n == "importlib" or (n not in stdlib and n not in local):
                raise ValueError(f"予測器の依存が閉じていない（許可外の import: {n!r} in {f.name}）")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("__import__", "exec", "eval", "compile"):
            raise ValueError(f"予測器に動的実行（{node.func.id}）が含まれる: {f.name}")


def make_isolated_predictor(spec: str, extra_path: str | None = None, timeout: float = DEFAULT_TIMEOUT,
                            max_reply_bytes: int = MAX_REPLY_BYTES, network: bool = False, hidden_paths=()):
    return IsolatedPredictor(spec, extra_path, timeout, max_reply_bytes, network, hidden_paths)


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
import sys, time, os
COUNTER = 0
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
def partial(train, test_inputs, cache):
    sys.stdout.write('{"out"'); sys.stdout.flush()   # 改行なしの部分出力のあとで待つ
    time.sleep(5)
    return {}
def boom(train, test_inputs, cache):
    raise ValueError("探索中の失敗")
def not_dict(train, test_inputs, cache):
    return [1, 2, 3]
class SneakyDict(dict):
    pass
class SneakyFloat(float):
    pass
def dict_subclass(train, test_inputs, cache):
    r = test_inputs[0]
    return SneakyDict({(r["race_id"], h["umaban"]): 0.5 for h in r["horses"]})
def float_subclass(train, test_inputs, cache):
    r = test_inputs[0]
    return {(r["race_id"], h["umaban"]): SneakyFloat(0.5) for h in r["horses"]}
def bool_key(train, test_inputs, cache):
    r = test_inputs[0]
    return {(r["race_id"], True): 0.5}
def counter(train, test_inputs, cache):
    global COUNTER
    COUNTER += 1
    return {("x", 1): COUNTER / 10}
def big(train, test_inputs, cache):
    return {("x", i): 0.5 for i in range(200000)}
def exit7(train, test_inputs, cache):
    sys.stdout.write('{"out": [[["x", 1], 0.5]]}\\n'); sys.stdout.flush()   # 正常な JSON を返してから異常終了
    os._exit(7)
def hashval(train, test_inputs, cache):
    return {("h", 1): (hash("abc") % 1000 + 1) / 1000}
def connect(train, test_inputs, cache):
    import socket
    try:
        socket.create_connection(("127.0.0.1", train[0]["port"]), timeout=2).close()
        return {("n", 1): 1.0}   # 接続できた
    except OSError:
        return {("n", 1): 0.5}   # 接続できない（遮断されている）
def cwd_file(train, test_inputs, cache):
    open("leftover.txt", "w").write("x")
    return {("x", 1): 0.5}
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
                     "fetched_at": (bb._utc(f"{view['race_date']}T09:00:00+09:00") - timedelta(minutes=1)).isoformat()})
                for h in view["horses"]]

    cache = bb.build_feature_cache(records, features)

    def run(pred):  # 仕様の仮説定義は、実行する予測関数そのものの SHA に固定する
        sp = bb.frozen_split_spec(records, allowed_features={"snapshot": ["q"]}, allow_post_time_as_result_proxy=True,
                                  lockbox_start="2099-01-01", hypothesis_family={"p": bb.hypothesis_definition_sha(pred)},
                                  correction_method="none")
        return bb.evaluate_batch(sp, records, {"p": pred}, cache, expected_sha256=sp["sha256"],
                                 correction_method="none", lockbox_start="2099-01-01", ledger_path=None, mode="selftest")

    def expect(exc_type, fn, must=""):
        try:
            fn()
        except exc_type as exc:
            if must and must not in str(exc):
                raise AssertionError(f"例外は出たが期待内容なし: {exc}")
            return
        raise AssertionError(f"{exc_type.__name__} が発生しなかった")

    def alive(pid):
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False

    # 1. 別プロセス版と同内容の同一プロセス版の結果が一致（健全性）
    def inproc_market(train, test_inputs, c):
        return {(r["race_id"], h["umaban"]): c[(r["race_id"], h["umaban"])]["q"]
                for r in test_inputs for h in r["horses"]}
    iso = make_isolated_predictor("iso_pred_mod:market", extra_path=str(tmp))
    a, b = run(inproc_market), run(iso)
    da = [(w["n_races"], (w["stats"] or {}).get("mean_diff_model_minus_market")) for w in a["results"]["p"]]
    db = [(w["n_races"], (w["stats"] or {}).get("mean_diff_model_minus_market")) for w in b["results"]["p"]]
    assert da == db, f"別プロセス版と同一プロセス版の結果が不一致: {da} {db}"

    # 2. 親のメモリ（クロージャ・グローバル）が見えない
    __main__.SECRET_RECORDS = records
    try:
        iso = make_isolated_predictor("iso_pred_mod:peek", extra_path=str(tmp))
        out = iso([], [{"race_id": "x", "race_date": "2023-01-01", "horses": [{"umaban": 1}, {"umaban": 2}]}], {})
    finally:
        del __main__.SECRET_RECORDS
    assert all(abs(v - 0.25) < 1e-12 for v in out.values()), f"親のメモリが予測器から見えた: {out}"

    # 3. 例外・dict でない返り値・派生型・不正キーは、JSON 化の前に拒否される（R8-01）
    expect(IsolatedPredictorError, lambda: make_isolated_predictor("iso_pred_mod:boom", extra_path=str(tmp))([], [], {}), "")
    expect(IsolatedPredictorError, lambda: make_isolated_predictor("iso_pred_mod:not_dict", extra_path=str(tmp))([], [], {}), "dict そのもの")
    ti = [{"race_id": "x", "race_date": "2023-01-01", "horses": [{"umaban": 1}]}]
    expect(IsolatedPredictorError, lambda: make_isolated_predictor("iso_pred_mod:dict_subclass", extra_path=str(tmp))([], ti, {}), "dict そのもの")
    expect(IsolatedPredictorError, lambda: make_isolated_predictor("iso_pred_mod:float_subclass", extra_path=str(tmp))([], ti, {}), "型")
    expect(IsolatedPredictorError, lambda: make_isolated_predictor("iso_pred_mod:bool_key", extra_path=str(tmp))([], ti, {}), "キー")

    # 4. タイムアウト: 無出力・部分出力（改行なし）のどちらも、期限+余裕内に TimeoutError で止まり、子プロセスは残らない（R8-03・R8-07）
    for name in ("slow", "partial"):
        iso = make_isolated_predictor(f"iso_pred_mod:{name}", extra_path=str(tmp), timeout=0.5)
        started = time.monotonic()
        expect(TimeoutError, lambda: iso([], [], {}))
        elapsed = time.monotonic() - started
        assert elapsed < 2.5, f"{name}: 期限を大幅に超えて待った ({elapsed:.2f}s)"
        time.sleep(0.2)
        assert not alive(iso.last_pid), f"{name}: タイムアウト後に子プロセスが残った"
        assert not Path(iso.last_cwd).exists(), f"{name}: 作業ディレクトリが残った"

    # 5. 状態の持ち越しがない（呼び出しごとに新規プロセス）（R8-06）
    iso = make_isolated_predictor("iso_pred_mod:counter", extra_path=str(tmp))
    first, second = iso([], [], {}), iso([], [], {})
    assert first == second == {("x", 1): 0.1}, f"呼び出し間で状態が残った: {first} {second}"
    # 6. 出力の上限
    iso = make_isolated_predictor("iso_pred_mod:big", extra_path=str(tmp), max_reply_bytes=1000)
    expect(IsolatedPredictorError, lambda: iso([], [], {}), "上限")
    time.sleep(0.2)
    assert not alive(iso.last_pid), "出力上限超過のあとに子プロセスが残った"
    # 7. 作業ディレクトリは呼び出しごとに削除される
    iso = make_isolated_predictor("iso_pred_mod:cwd_file", extra_path=str(tmp))
    iso([], [], {})
    assert not Path(iso.last_cwd).exists(), "作業ディレクトリが残った"

    # R9-04: 正常な JSON を返しても、子プロセスが異常終了（exit 非0）なら成功扱いにしない
    iso = make_isolated_predictor("iso_pred_mod:exit7", extra_path=str(tmp))
    expect(IsolatedPredictorError, lambda: iso([], [], {}), "異常終了")
    # R9-06: 応答の厳密検査（重複キー・不正UTF-8・不正な形・深すぎるネスト・桁数過多・NaN・余分なキー）は全て IsolatedPredictorError
    good = b'{"out": [[["a", 1], 0.5]]}\n'
    assert _parse_reply(good) == {("a", 1): 0.5}
    bad_replies = {
        "重複キー": b'{"out": [], "out": []}\n',
        "不正UTF-8": b'{"out": [[["a\xff", 1], 0.5]]}\n',
        "不正な形": b'{"out": [[1]]}\n',
        "out無し": b'{}\n',
        "余分なキー": b'{"out": [], "x": 1}\n',
        "深いネスト": b'{"out": ' + b"[" * 10000 + b"]" * 10000 + b"}\n",
        "桁数過多": b'{"out": [[["a", 1], ' + b"9" * 5001 + b"]]}\n",
        "NaN": b'{"out": [[["a", 1], NaN]]}\n',
        "キー重複": b'{"out": [[["a", 1], 0.5], [["a", 1], 0.6]]}\n',
        "bool馬番": b'{"out": [[["a", true], 0.5]]}\n',
        "改行無し": b'{"out": []}',
    }
    for name, raw in bad_replies.items():
        expect(IsolatedPredictorError, lambda: _parse_reply(raw), "")
    # R9-10: 子プロセス間で文字列ハッシュの順序が一致する（PYTHONHASHSEED=0 が効く）
    iso = make_isolated_predictor("iso_pred_mod:hashval", extra_path=str(tmp))
    hashes = {iso([], [], {})[("h", 1)] for _ in range(4)}
    assert len(hashes) == 1, f"子プロセス間でハッシュが一致しない: {hashes}"
    # ネットワーク遮断（unshare -n）: 親の loopback に接続できる通常実行と、できない遮断実行
    import socket
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(5)
    port = srv.getsockname()[1]
    try:
        normal = make_isolated_predictor("iso_pred_mod:connect", extra_path=str(tmp), network=True)
        assert normal([{"port": port}], [], {})[("n", 1)] == 1.0, "通常実行で loopback に接続できない（テスト前提の崩れ）"
        # 既定は遮断（network=False）。unshare がある環境では省略せず必ず検査する（P0-1(c)）。
        import inspect as _insp
        assert _insp.signature(IsolatedPredictor.__init__).parameters["network"].default is False, "既定の network は False（遮断）であること"
        if shutil.which("unshare") is not None:
            sealed = make_isolated_predictor("iso_pred_mod:connect", extra_path=str(tmp))
            out = sealed([{"port": port}], [], {})
            assert out[("n", 1)] == 0.5, "既定（遮断）でも親の loopback に接続できた"
            print("NETWORK-DENY-EVIDENCE: default network=False, loopback connect blocked -> 0.5 (unshare -n)")
        else:
            try:
                make_isolated_predictor("iso_pred_mod:connect", extra_path=str(tmp), network=False)([{"port": port}], [], {})
            except (RuntimeError, IsolatedPredictorError):
                print("NETWORK-DENY-EVIDENCE: unshare 不在のため network=False は明示的に拒否（無言で通信を許さない）")
            else:
                raise AssertionError("unshare 不在で network=False が無言で通った")
    finally:
        srv.close()

    # ファイルシステム隔離と入出力の許可（P0-1, DEFINITION_INTEGRITY）
    import tempfile as _tf
    import shutil as _sh
    secret_dir = _tf.mkdtemp(prefix="iso_secret_")          # 予測器の許可パス外
    ext_cfg = os.path.join(secret_dir, "config.json")
    Path(ext_cfg).write_text('{"w": 0.5}', encoding="utf-8")
    (tmp / "fs_probe_mod.py").write_text(f"""
import json
def read_secret(train, test_inputs, cache):
    with open({ext_cfg!r}, encoding="utf-8") as fh:
        s = fh.read()
    return {{("f", 1): 0.5 if '"w": 0.5' in s else 0.4}}
""", encoding="utf-8")
    # (a) 許可パス外の読み取りは、隠蔽の有無によらず拒否される（外部設定に依存する出力を作れない）
    refused = make_isolated_predictor("fs_probe_mod:read_secret", extra_path=str(tmp))
    expect(IsolatedPredictorError, lambda: refused([], [], {}), "")
    print("FS-DENY-EVIDENCE: read outside allowed roots refused (PermissionError in child), no hidden path needed")
    # (b) 隠蔽（tmpfs）と併用しても拒否される
    iso_fs = make_isolated_predictor("fs_probe_mod:read_secret", extra_path=str(tmp), hidden_paths=[secret_dir])
    expect(IsolatedPredictorError, lambda: iso_fs([], [], {}), "")
    # (b2) 第6ラウンド FAIL3: 許可されたディレクトリ fd を基点に、相対パスで許可外のファイルを開く probe は拒否される
    target = Path(secret_dir) / "dirfd_target.txt"
    target.write_text("SECRET-DIRFD", encoding="utf-8")
    (tmp / "dirfd_probe_mod.py").write_text("""
import os
def probe(train, test_inputs, cache):
    base = os.path.dirname(os.path.abspath(__file__))
    target = open(base + '/target_path.txt', encoding='utf-8').read().strip()
    rel = os.path.relpath(target, base)
    fd = os.open(base, os.O_RDONLY)
    f = os.open(rel, os.O_RDONLY, dir_fd=fd)
    return {("i", 1): 0.5 if os.read(f, 100) else 0.4}
""", encoding="utf-8")
    (tmp / "target_path.txt").write_text(str(target), encoding="utf-8")
    dirfd = make_isolated_predictor("dirfd_probe_mod:probe", extra_path=str(tmp))
    expect(IsolatedPredictorError, lambda: dirfd([], [], {}), "")
    print("DIRFD-DENY-EVIDENCE: relative open via allowed dir fd to outside file refused (FAIL3 probe)")
    # (c) 許可パス内の設定は読める。内容を変えると定義が変わる（依存閉包の一部）
    (tmp / "cfg_inside.json").write_text('{"w": 0.5}', encoding="utf-8")
    (tmp / "inside_mod.py").write_text("""
def read_inside(train, test_inputs, cache):
    with open(__file__.rsplit('/', 1)[0] + '/cfg_inside.json', encoding='utf-8') as fh:
        w = fh.read()
    return {("i", 1): 0.5 if '"w": 0.5' in w else 0.4}
""", encoding="utf-8")
    inside = make_isolated_predictor("inside_mod:read_inside", extra_path=str(tmp))
    assert inside([], [], {}) == {("i", 1): 0.5}, "許可パス内の設定が読めない"
    # 第6ラウンド FAIL3: 構築後の元ファイルの差し替えは、固定コピーのため実行内容に反映されない（照合後の差し替えを防ぐ）。
    # 変更を反映させるには作り直す（新しいコピーで照合し直す）。
    (tmp / "cfg_inside.json").write_text('{"w": 0.9}', encoding="utf-8")
    assert inside([], [], {}) == {("i", 1): 0.5}, "照合後の差し替えが実行に反映された（固定コピーになっていない）"
    rebuilt = make_isolated_predictor("inside_mod:read_inside", extra_path=str(tmp))
    assert rebuilt([], [], {}) == {("i", 1): 0.4}, "作り直した predictor に変更が反映されない"
    print("INSIDE-CONFIG-EVIDENCE: in-root config read; post-verification edit does not reach the pinned copy; rebuild reflects it")
    _sh.rmtree(secret_dir, ignore_errors=True)

    print("isolated_predictor.py 自己テストOK（同一プロセス版と結果一致、親メモリ非可視、JSON化前の厳密型検査、"
          "タイムアウト・部分出力でのプロセス回収、状態の非持ち越し、出力上限、作業ディレクトリの削除）")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        print(__doc__)
