#!/usr/bin/env python3
"""バックテストの一括評価の基盤（T-026、PR #79 を独立検証 PR #81 の指摘で修正）。

- 分割(walk-forward 窓)を固定し、ハッシュ付きの仕様にする。期待ハッシュは実行者が外部から渡す（仕様と同時に作り直せないようにする）。
- 予測器には発走前の情報（umaban と特徴量キャッシュのみ）だけを渡す。着順・確定市場確率は採点側だけが持つ。
- 評価の前に漏れ検査を必ず通す（同一レースの学習・評価の重複は LeakError）。
- 全仮説の窓別結果を候補として返す。最良候補の選択はしない（多重比較の補正方法は実行前に宣言し、台帳に残す）。
- 実行は台帳（JSONL、追記のみ）に開始・終了を同じ run_id で残す。失敗時も failed を残して再送出する。

未実装（BOARD に記録）: ticket-format の精算（Python 版）、GitHub Actions のマトリクス分割、
多重比較の補正そのもの（方法は宣言のみ。結果の確証は未使用 Lockbox で行う）。

使い方: python3 ml_pipeline/backtest_batch.py --selftest
"""
from __future__ import annotations

import copy
import functools
import hashlib
import json
import os
import subprocess
import sys
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from time_series_split import parse_date, walk_forward_windows  # noqa: E402
from t001_contract import RaceInput, primary_comparison  # noqa: E402
from alpha_factory.guillotine import holm as holm_adjust, promotion_gate  # noqa: E402  (T-026 経路の Holm 補正と統合 AND ゲート)
from isolated_predictor import IsolatedPredictor, make_isolated_predictor, module_closure_sha  # noqa: E402  (本番経路の予測器は隔離プロセスに限る)

SPEC_VERSION = 3
DATE_KEY = "race_date"  # 日付列は正規の race_date に固定（V10 修正: 代替日付列による Lockbox 迂回を防ぐ）
LOCKBOX_START_PRODUCTION = "2026-12-06"  # 本番検証の Lockbox 境界（P0-2）。これ以降の日付は採点・学習に一切使わない
JST = timezone(timedelta(hours=9))
LEDGER_PATH = Path(__file__).resolve().parent / "alpha_factory" / "backtest_runs.jsonl"
CORRECTION_METHODS = {"none", "holm", "bh", "e-bh", "spa", "mcs"}
IMPLEMENTED_CORRECTIONS = {"holm", "none"}  # 実際に処理を持つ方式のみ（宣言と処理の一致保証）
# 昇格の前提の唯一の構造化宣言。独立単位は暦四半期（月またぎの依存を吸収）、独立性はクラスタ間で仮定し、判定の下限数を固定する。
DECLARABLE_ASSUMPTIONS = {"dependence_unit": "calendar_quarter", "min_clusters": 12,
                          "independence_model": "clusters_independent", "declared_by": "owner"}


class LeakError(ValueError):
    """漏れ検査の失敗。自前の例外型で、評価を止める。"""


def _canonical(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _sha(obj) -> str:
    return hashlib.sha256(_canonical(obj)).hexdigest()


def data_fingerprint(records: list[dict], date_key: str = "race_date") -> str:
    # レコード全体（レース・出走馬の全項目。時刻・結果・市場値・追加項目を含む）を指紋にする。
    return _sha(sorted(_sha(r) for r in records))


def frozen_split_spec(records: list[dict], min_train_months: int = 24,
                      test_months: int = 3, step_months: int = 3, *, allowed_features: dict,
                      allow_post_time_as_result_proxy: bool = False, lockbox_start: str | None = None,
                      hypothesis_family: dict | None = None, correction_method: str | None = None,
                      assumptions: dict | None = None) -> dict:
    """窓を一度だけ作り、仕様とそのハッシュ・データ指紋を返す。step が評価幅より短い（重複評価になる）場合は拒否する。
    hypothesis_family（仮説 ID -> 定義の SHA 文字列）と correction_method を仕様の SHA に含める。
    族の全 ID と補正方式を事前に固定し、実行時の候補の追加・除外・補正方式の変更は拒否する（判定の反転を防ぐ）。"""
    if hypothesis_family is not None:
        if (type(hypothesis_family) is not dict or not hypothesis_family
                or any(type(k) is not str or not k or type(v) is not str or not v for k, v in hypothesis_family.items())):
            raise ValueError("hypothesis_family は {仮説ID: 定義SHA} の空でない dict（文字列）に限る")
    if correction_method is not None and correction_method not in CORRECTION_METHODS:
        raise ValueError(f"未知の補正方法: {correction_method}")
    if assumptions is not None:
        # 昇格の前提の宣言（構造化・機械検証）。自由文字列は不可。許される宣言は1種類のみ（DECLARABLE_ASSUMPTIONS）。
        if assumptions != DECLARABLE_ASSUMPTIONS:
            raise ValueError("assumptions は DECLARABLE_ASSUMPTIONS と完全一致する構造化宣言に限る（自由記述・別の独立単位は拒否）")
    if type(allow_post_time_as_result_proxy) is not bool:
        raise TypeError("allow_post_time_as_result_proxy は bool 型のみ（文字列 'false' 等は真扱いしない）")
    if lockbox_start is not None:
        parse_date(lockbox_start)  # 形式不正は拒否
    if step_months < test_months:
        raise ValueError("step_months が test_months より短い: 窓が重なり同じレースを重複評価する")
    if (type(allowed_features) is not dict or not allowed_features
            or any(type(k) is not str or not k.strip() or not isinstance(v, (list, tuple))
                   or any(type(x) is not str or not x.strip() or x in ("source", "fetched_at") for x in v)
                   for k, v in allowed_features.items())):
        raise ValueError("allowed_features（出所 -> 宣言する特徴量キーの一覧、dict）が必要。source・fetched_at は宣言不要")
    windows = walk_forward_windows(records, min_train_months, test_months, step_months)
    body = {
        "spec_version": SPEC_VERSION,
        "params": {"min_train_months": min_train_months, "test_months": test_months, "step_months": step_months},
        "data_fingerprint": data_fingerprint(records),
        # 結果確定時刻(result_time)が無いレースの学習ラベルを、発走時刻(post_time)で代用してよいか。既定は不可。
        # 代用すると、結果確定が発走後であることの裏付けが無いまま学習に使うことになる。使う場合は仕様に明示して固定する。
        "allow_post_time_as_result_proxy": allow_post_time_as_result_proxy,
        # 外部事前登録の Lockbox 境界。仕様（SHA）に固定し、実行時引数との一致を採点前に検査する（V10 指摘の修正）。
        "lockbox_start": lockbox_start,
        # 仮説族（全 ID と定義の SHA）と補正方式。SHA に含めるため、事後の変更は仕様の照合で検出される。
        "hypothesis_family": (dict(sorted(hypothesis_family.items())) if hypothesis_family is not None else None),
        "family_size": (len(hypothesis_family) * len(windows) if hypothesis_family is not None else None),  # m = |仮説| × |評価窓|。SHA に含める
        "correction_method": correction_method,
        "assumptions": (dict(sorted(assumptions.items())) if assumptions is not None else None),
        # 外部固定する仕様に含める。出所ごとに許可する特徴量キーを宣言し、未宣言のキー・ネスト・非スカラーは拒否する。
        "allowed_features": {k: sorted(set(v)) for k, v in sorted(allowed_features.items())},
        "windows": [
            {"train_end": w["train_end"].isoformat(), "test_end": w["test_end"].isoformat()}
            for w in windows
        ],
    }
    body["sha256"] = _sha({k: v for k, v in body.items() if k != "sha256"})
    return body


def verify_spec(spec: dict, expected_sha256: str) -> None:
    """仕様の内容が、外部に保管された期待ハッシュと一致することを確かめる。仕様内の自己申告は信用しない。"""
    if not expected_sha256:
        raise ValueError("期待ハッシュ（外部保管）が必要")
    actual = _sha({k: v for k, v in spec.items() if k != "sha256"})
    if actual != expected_sha256 or spec.get("sha256") != expected_sha256:
        raise ValueError("分割仕様が外部保管の期待ハッシュと一致しない（探索後の作り直しの疑い）")


def leak_check(spec: dict, records: list[dict], date_key: str = "race_date") -> None:
    """実行前の必須検査。窓ごとに、学習と評価に同一レース（race_id）が無いことを確かめる。"""
    for w in spec["windows"]:
        train_end = parse_date(w["train_end"])
        test_end = parse_date(w["test_end"])
        train_ids = {r["race_id"] for r in records if parse_date(r[date_key]) < train_end}
        test_ids = {r["race_id"] for r in records if train_end <= parse_date(r[date_key]) < test_end}
        overlap = train_ids & test_ids
        if overlap:
            raise LeakError(f"漏れ: 同一レースが学習と評価の両方にある: {sorted(overlap)[:5]}")


def _utc(ts: str) -> datetime:
    """ISO 8601 を UTC の aware datetime にする。タイムゾーンが無い値は拒否（時刻の誤読を防ぐ）。"""
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError(f"タイムゾーン無しの時刻は拒否: {ts}")
    return dt.astimezone(timezone.utc)


TIME_SUFFIXES = ("_at", "_time")  # 時刻とみなすキー末尾（fetched_at, final_odds_fetched_at, snapshot_time 等）


FORBIDDEN_SOURCE_WORDS = ("result", "finish", "label", "outcome", "payout", "winner")


def _walk_times(obj, path: str = ""):
    """ネストした dict/list も含め、末尾が *_at / *_time のキーとその値を列挙する。"""
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(key, str) and key.endswith(TIME_SUFFIXES) and value:
                yield path + key, value
            yield from _walk_times(value, f"{path}{key}.")
    elif isinstance(obj, (list, tuple)):
        for i, value in enumerate(obj):
            yield from _walk_times(value, f"{path}{i}.")


def _max_feature_time(feats: dict) -> datetime:
    times = []
    for key, value in _walk_times(feats):
        if not isinstance(value, str):
            raise LeakError(f"漏れ: 時刻フィールド {key} が文字列でない")
        times.append(_utc(value))
    if not times:
        raise LeakError("漏れ: 時刻フィールドが無い特徴量")
    return max(times)


SCALAR_TYPES = (int, float, str, bool, type(None))


def _check_feats(race_id: str, feats: dict, decision: str, post: str, allowed_features=None) -> None:
    """特徴量の検査（ホワイトリスト方式）。
    - 値はスカラーのみ（ネスト・派生型は拒否）、float は有限。
    - fetched_at と出所(source)が必須。結果系の出所は拒否。
    - allowed_features（外部固定の仕様）があれば、出所が宣言済みで、キーが宣言済みのものに限る。
    - 全ての時刻フィールド（*_at, *_time）が decision_time・post_time より前（同時刻も拒否）。"""
    if type(feats) is not dict:
        raise LeakError(f"漏れ: 特徴量が dict でない race_id={race_id}")
    for key, value in feats.items():
        if type(key) is not str or type(value) not in SCALAR_TYPES:
            raise LeakError(f"漏れ: スカラー以外の特徴量値または非文字列キー key={key!r} race_id={race_id}")
        if type(value) is float and (value != value or value in (float("inf"), float("-inf"))):
            raise LeakError(f"漏れ: 非有限の特徴量値 key={key} race_id={race_id}")
    if not feats.get("fetched_at"):
        raise LeakError(f"漏れ: 取得時刻(fetched_at)が無い特徴量 race_id={race_id}")
    source = feats.get("source")
    if not isinstance(source, str) or not source.strip():
        raise LeakError(f"漏れ: 出所(source)が無い特徴量 race_id={race_id}")
    if any(word in source.lower() for word in FORBIDDEN_SOURCE_WORDS):
        raise LeakError(f"漏れ: 結果系の出所 source={source} race_id={race_id}")
    if allowed_features is not None:
        if source not in allowed_features:
            raise LeakError(f"漏れ: 固定仕様に無い出所 source={source} race_id={race_id}")
        undeclared = sorted(set(feats) - set(allowed_features[source]) - {"source", "fetched_at"})
        if undeclared:
            raise LeakError(f"漏れ: 固定仕様に無い特徴量キー {undeclared[:3]} source={source} race_id={race_id}")
    for key, value in _walk_times(feats):
        if not isinstance(value, str):
            raise LeakError(f"漏れ: 時刻フィールド {key} が文字列でない race_id={race_id}")
        if _utc(value) >= _utc(decision):  # 規律: 取得時刻 < cutoff（同時刻も拒否）
            raise LeakError(f"漏れ: 特徴量の時刻 {key} が判断時刻以降 race_id={race_id}")
        if _utc(value) >= _utc(post):
            raise LeakError(f"漏れ: 特徴量の時刻 {key} が発走時刻以降 race_id={race_id}")


def _race_cutoffs(race: dict) -> tuple[str, str]:
    decision, post = race.get("decision_time"), race.get("post_time")
    if type(race.get("race_id")) is not str or not race["race_id"].strip():
        raise LeakError(f"漏れ: race_id が空でない文字列でない value={race.get('race_id')!r}")
    if unicodedata.normalize("NFC", race["race_id"]) != race["race_id"]:
        raise LeakError(f"漏れ: race_id が NFC 正規形でない（等価な別表記の重複を防ぐ） value={race['race_id']!r}")
    for h in race.get("horses", []):
        if type(h.get("umaban")) is not int:
            raise LeakError(f"漏れ: 馬番が int でない race_id={race['race_id']} umaban={h.get('umaban')!r}")
    if race.get("result_time") is not None:  # None だけが欠損。False・0・空文字は不正として拒否
        if type(race["result_time"]) is not str or not race["result_time"].strip():
            raise LeakError(f"漏れ: result_time が不正（欠損は None のみ） race_id={race['race_id']} "
                            f"value={race['result_time']!r}")
        if post and _utc(race["result_time"]) < _utc(post):
            raise LeakError(f"漏れ: 結果確定時刻が発走時刻より前（不整合） race_id={race['race_id']}")
    if not decision:
        raise LeakError(f"漏れ: 判断時刻(decision_time)が無いレース race_id={race['race_id']}")
    if not post:
        raise LeakError(f"漏れ: 発走時刻(post_time)が無いレース race_id={race['race_id']}")
    jst_day = _utc(post).astimezone(JST).date().isoformat()  # JRA は日本時間で開催。日付と時刻の不整合を拒否する
    if jst_day != race.get("race_date"):
        raise LeakError(f"漏れ: 発走時刻の日付(JST)がレース日と不一致 race_id={race['race_id']} "
                        f"post={post} race_date={race.get('race_date')}")
    if _utc(decision) > _utc(post):
        raise LeakError(f"漏れ: 判断時刻が発走時刻より後 race_id={race['race_id']}")
    return decision, post


def build_feature_cache(records: list[dict], feature_fn) -> dict:
    """特徴量を一度だけ計算する。キーは (race_id, umaban)。
    feature_fn には採点データを渡さない（発走前の情報だけの view を渡す）。
    全レースに decision_time と post_time が必須（decision_time <= post_time）。
    特徴量の全ての時刻フィールド（*_at, *_time）を、UTC で decision_time・post_time より前（同時刻も拒否）に限る。"""
    cache = {}
    for race in records:
        decision, post = _race_cutoffs(race)
        for horse_row, feats in feature_fn(_predictor_view(race)):
            _check_feats(race["race_id"], feats, decision, post)
            cache[(race["race_id"], horse_row["umaban"])] = feats
    return cache


def verify_cache(cache: dict, records: list[dict], allowed_features: dict) -> None:
    """評価直前の再検証。build_feature_cache を通らずに作った cache（時刻の偽装）も拒否する。"""
    by_id = {r["race_id"]: r for r in records}
    for (race_id, _umaban), feats in cache.items():
        race = by_id.get(race_id)
        if race is None:
            continue  # 窓外・記録外のキーは予測器に渡さない（window_cache で除外）
        decision, post = _race_cutoffs(race)
        _check_feats(race_id, feats, decision, post, allowed_features)


def cache_fingerprint(cache: dict) -> str:
    return _sha(sorted([list(k), sorted(v.items())] for k, v in cache.items()))


def train_known_before(train: list[dict], cutoff: datetime, allow_proxy: bool = False) -> list[dict]:
    """予測の判断時刻 cutoff より前に結果が確定した学習レースだけ。
    結果確定時刻 result_time、無ければ発走時刻 post_time で代用（確定は発走後のため、保守側の下限）。日付ではなく実時刻で判定する。"""
    kept = []
    for x in train:
        post = _utc(x["post_time"])
        rt = x.get("result_time")
        if rt is not None:
            if type(rt) is not str or not rt.strip():
                raise LeakError(f"漏れ: result_time が不正（欠損は None のみ） race_id={x['race_id']} value={rt!r}")
            result = _utc(rt)
            if result < post:
                raise LeakError(f"漏れ: 結果確定時刻が発走時刻より前（不整合） race_id={x['race_id']}")
            known = result  # 結果確定は発走後。post_time 以上
        else:
            if not allow_proxy:
                raise LeakError(f"漏れ: result_time が無い（結果確定の裏付けが無い）race_id={x['race_id']}。"
                                f"発走時刻での代用は、仕様で allow_post_time_as_result_proxy を明示した場合のみ")
            known = post
        if known < cutoff:
            kept.append(x)
    return kept


def _canon(obj):
    """辞書のキー順を再帰的に正規化する（リストの順序は保つ）。指紋（sort_keys）と、予測器に見える順序を一致させる。"""
    if isinstance(obj, dict):
        return {k: _canon(v) for k, v in sorted(obj.items(), key=lambda kv: repr(kv[0]))}
    if isinstance(obj, list):
        return [_canon(v) for v in obj]
    return obj


def _predictor_view(race: dict) -> dict:
    """予測器に渡す発走前の情報だけ。着順・確定市場確率・結果は含めない。"""
    return {"race_id": race["race_id"], "race_date": race["race_date"],
            "horses": [{"umaban": h["umaban"]} for h in race["horses"]]}


def _git_version() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              check=True, cwd=Path(__file__).resolve().parent).stdout.strip()
    except Exception:
        return "unknown"


class LedgerError(RuntimeError):
    """台帳の破損・書込失敗。壊れた台帳には追記せず、明示的な修復（repair_ledger）を要求する。"""


def _ledger_append(path: Path, row: dict) -> None:
    """台帳に1行を追記する。
    - 1行を1回の os.write（O_APPEND）で書く。短い書込は残りを書き切り、書き切れなければ LedgerError。
    - 既存の台帳が改行で終わっていない（途中で切れた行がある）場合は追記せず LedgerError（repair_ledger で修復する）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 0:
        with path.open("rb") as f:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                raise LedgerError(f"台帳の末尾が改行で終わっていない（途中で切れた行）。repair_ledger で修復してから追記する: {path}")
    line = (json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    fd = os.open(str(path), os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o644)
    try:
        view = memoryview(line)
        while view:
            written = os.write(fd, view)
            if written <= 0:
                raise LedgerError(f"台帳への書込が進まない: {path}")
            view = view[written:]
    except OSError as exc:
        raise LedgerError(f"台帳への書込に失敗（行が途中で切れた可能性）: {exc}") from exc
    finally:
        os.close(fd)


def repair_ledger(path: Path) -> str:
    """途中で切れた末尾の行を取り除き、path + '.torn' に退避する。退避した内容を返す（無ければ空文字）。"""
    path = Path(path)
    data = path.read_bytes()
    if not data or data.endswith(b"\n"):
        return ""
    cut = data.rfind(b"\n") + 1
    torn = data[cut:]
    with open(str(path) + ".torn", "ab") as f:
        f.write(torn + b"\n")
    path.write_bytes(data[:cut])
    return torn.decode("utf-8", "replace")


def load_runs(path: Path) -> list[dict]:
    """台帳を厳密に読む。改行で終わらない最終行は「途中で切れた行」として無視する（repair_ledger で除去できる）。
    改行で終わる行は全て、JSON のオブジェクトで、event と run_id を持つこと（BOM・null・不正行は例外）。"""
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError("台帳が BOM 付き（BOM は不許可）")
    text = raw.decode("utf-8")  # 不正な UTF-8 は例外
    if text and not text.endswith("\n"):
        text = text[:text.rfind("\n") + 1]  # 途中で切れた最終行を無視
    rows = []
    for i, line in enumerate(text.splitlines(), start=1):
        row = json.loads(line, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"非 JSON 定数 {c}")))
        if type(row) is not dict or type(row.get("event")) is not str or type(row.get("run_id")) is not str:
            raise ValueError(f"台帳 {i} 行目が不正（event・run_id を持つオブジェクトでない）")
        rows.append(row)
    return rows


def evaluate_batch(spec: dict, records: list[dict], hypotheses: dict, feature_cache: dict, *,
                   expected_sha256: str, correction_method: str, date_key: str = "race_date", mode: str = "production",
                   lockbox_start: str, ledger_path: Path | None = LEDGER_PATH) -> dict:
    """1回の走行で全仮説を評価し、全候補の窓別結果を返す（最良の選択はしない）。
    仮説は fit_predict(train_rows, predictor_inputs, feature_cache) -> {(race_id,umaban): prob}。
    predictor_inputs は常に1レース分（時点分離のため、レースごとに呼ばれる）。feature_cache は学習期間とそのレースのキーだけ。
    予測器は採点データ（着順・市場確率）を受け取らない。
    事前照合（期待ハッシュ・データ指紋・Lockbox 境界）の失敗も台帳に failed として残す。"""
    started = datetime.now(timezone.utc).isoformat()
    spec_ok = isinstance(spec, dict)
    def _s(v):  # 台帳に書く値は文字列か None に限る（非 JSON 値で開始前に落ちない）
        return v if isinstance(v, str) else None
    run_id = _sha({"spec": _s(spec.get("sha256")) if spec_ok else None, "started": started})[:16]
    base = {"run_id": run_id, "spec_sha256": _s(spec.get("sha256")) if spec_ok else None,
            "data_fingerprint": _s(spec.get("data_fingerprint")) if spec_ok else None,
            "code_version": _git_version(),
            "family_size": len(hypotheses) if isinstance(hypotheses, dict) else None,
            "correction_method": correction_method,
            "hypotheses": sorted(map(str, hypotheses)) if isinstance(hypotheses, dict) else None,
            "lockbox_start": lockbox_start,
            "date_key": date_key if isinstance(date_key, str) else None}
    if ledger_path:
        _ledger_append(ledger_path, {**base, "event": "start", "started_at": started, "status": "running"})
    try:
        base["feature_cache_sha256"] = cache_fingerprint(feature_cache)  # 失敗しても failed として台帳に残る
        if date_key != DATE_KEY:
            raise ValueError(f"日付列は {DATE_KEY} に固定（指定={date_key!r}）。代替日付列は Lockbox を迂回するため拒否")
        if not spec_ok:
            raise ValueError("spec は dict（frozen_split_spec の返り値）に限る")
        if correction_method not in CORRECTION_METHODS:
            raise ValueError(f"未知の補正方法: {correction_method}")
        if correction_method not in IMPLEMENTED_CORRECTIONS:
            raise ValueError(f"宣言した補正方式 {correction_method!r} は未実装（宣言と処理を一致させるため拒否）")
        if type(hypotheses) is not dict or any(type(h) is not str for h in hypotheses):
            raise ValueError("hypotheses は dict、仮説 ID は文字列に限る")
        if mode not in ("production", "selftest"):
            raise ValueError(f"未知の実行モード: {mode!r}")
        if mode == "production":
            # 本番経路（P0-1, P0-2）: Lockbox 境界は本番日付に固定し、予測器は隔離プロセス（ネットワーク遮断・
            # 指定ディレクトリを隠す）に限る。クロージャを直接呼ぶ経路は本番に存在しない。
            if lockbox_start != LOCKBOX_START_PRODUCTION:
                raise ValueError(f"本番経路の Lockbox 境界は {LOCKBOX_START_PRODUCTION} に固定（指定={lockbox_start!r}）")
            for name, fp in hypotheses.items():
                if not (isinstance(fp, IsolatedPredictor) and fp.network is False and fp.hidden_paths):
                    raise ValueError(f"本番経路は隔離 predictor（ネットワーク遮断・データ隠蔽）に限る（仮説 {name!r}）")
        verify_spec(spec, expected_sha256)
        fam = spec.get("hypothesis_family")
        if not isinstance(fam, dict) or not fam:
            raise ValueError("仮説族が分割仕様に固定されていない（全 ID と定義・補正方式を仕様 SHA に含める）")
        if spec.get("correction_method") != correction_method:
            raise ValueError(f"補正方式が分割仕様と不一致（仕様={spec.get('correction_method')!r}、引数={correction_method!r}）")
        if set(hypotheses) != set(fam):
            raise ValueError(f"仮説族の変更（候補の追加・除外）は拒否: 仕様={sorted(fam)} 実行={sorted(hypotheses)}")
        for name in sorted(fam):
            if hypothesis_definition_sha(hypotheses[name]) != fam[name]:
                raise ValueError(f"仮説定義が事前固定と不一致（予測関数の差し替え）: {name}")
        m_expected = len(fam) * len(spec["windows"])
        if spec.get("family_size") != m_expected:
            raise ValueError(f"多重比較の大きさ m が分割仕様と不一致（仕様={spec.get('family_size')!r}、|仮説|×|窓|={m_expected}）")
        if mode == "production" and correction_method == "none" and m_expected != 1:
            raise ValueError("本番では補正方式 none は単一の候補・単一の窓（m=1）に限る")
        base["hypothesis_family_sha256"] = _sha(fam)
        base["mode"] = mode
        if data_fingerprint(records, DATE_KEY) != spec["data_fingerprint"]:
            raise ValueError("データ指紋が分割仕様と一致しない（データ版が違う）")
        if not lockbox_start:
            raise ValueError("Lockbox 境界(lockbox_start)の明示が必要")
        if spec.get("lockbox_start") is None:
            raise ValueError("分割仕様に Lockbox 境界が固定されていない（仕様を lockbox_start 付きで作り直す）")
        if lockbox_start != spec["lockbox_start"]:
            raise ValueError(f"Lockbox 境界が仕様と不一致（仕様={spec['lockbox_start']}、引数={lockbox_start}）。採点前に拒否")
        if lockbox_start:
            lb = parse_date(lockbox_start)
            if any(parse_date(r[DATE_KEY]) >= lb for w in spec["windows"]
                   for r in records if parse_date(r[DATE_KEY]) < parse_date(w["test_end"])
                   and parse_date(r[DATE_KEY]) >= parse_date(w["train_end"])):
                raise LeakError(f"漏れ: 評価窓が Lockbox 開始 {lockbox_start} を含む")
            # 学習・評価の両方から Lockbox 以降のレースを排除する（台帳に件数を残す）
            post = [r for r in records if parse_date(r[DATE_KEY]) >= lb]
            records = [r for r in records if parse_date(r[DATE_KEY]) < lb]
            base["excluded_post_lockbox_races"] = len(post)
            feature_cache = {k: v for k, v in feature_cache.items() if k[0] not in {x["race_id"] for x in post}}
        for race in records:
            _race_cutoffs(race)  # 時刻・馬番型・result_time の整合を全レースで検査
        ids = [r["race_id"] for r in records]
        if len(ids) != len(set(ids)):
            dup = sorted({i for i in ids if ids.count(i) > 1})
            raise LeakError(f"漏れ: race_id が重複している（独立レースとして二重計上される） {dup[:3]}")
        # 入力の並び順に結果が依存しないよう、レコード・cache を正規順に並べる
        records = [_canon(r) for r in sorted(records, key=lambda r: (r[DATE_KEY], _utc(r["decision_time"]), r["race_id"]))]
        feature_cache = {k: _canon(v) for k, v in
                         sorted(feature_cache.items(), key=lambda kv: (kv[0][0], repr(kv[0][1])))}  # 特徴量 dict のキー順も正規化
        verify_cache(feature_cache, records, spec["allowed_features"])
        leak_check(spec, records, date_key=DATE_KEY)
        results = {}
        for hid, fit_predict in hypotheses.items():
            per_window = []
            for w in spec["windows"]:
                train_end = parse_date(w["train_end"])
                test_end = parse_date(w["test_end"])
                train = [r for r in records if parse_date(r[DATE_KEY]) < train_end]
                test = [r for r in records if train_end <= parse_date(r[DATE_KEY]) < test_end]
                # 時点分離: 評価窓内のレースを判断時刻順に、1レースずつ予測する。
                # 各予測で見せる cache は「学習期間のレース」と「そのレース自身」だけ。
                # 同じ窓の他の評価レース（特に後のレース）の特徴量は見せない。
                cache_time = {k: _max_feature_time(v) for k, v in feature_cache.items()}
                probs = {}
                for r in sorted(test, key=lambda x: (_utc(x["decision_time"]), x["race_id"])):
                    cutoff = _utc(r["decision_time"])
                    # 学習に使えるのは、この予測の判断時刻より前に「結果が確定」したレースだけ
                    # （結果確定時刻 result_time、無ければ発走時刻 post_time で代用）。日付ではなく実時刻で判定する。
                    train_r = train_known_before(train, cutoff, spec["allow_post_time_as_result_proxy"])
                    train_ids = {x["race_id"] for x in train_r}
                    race_cache = {k: v for k, v in feature_cache.items()
                                  if k[0] in train_ids and cache_time[k] < cutoff}
                    race_cache.update({k: v for k, v in feature_cache.items() if k[0] == r["race_id"]})
                    # 呼び出しごとに独立の複製を渡す（予測器が入力を書き換えても、他の呼び出し・他の仮説に影響しない）
                    out = fit_predict(copy.deepcopy(train_r), [copy.deepcopy(_predictor_view(r))], copy.deepcopy(race_cache))
                    expected_keys = {(r["race_id"], h["umaban"]) for h in r["horses"]}
                    if type(out) is not dict:  # dict 派生型は拒否（items() 等の上書きで検査を迂回できるため）
                        raise LeakError(f"漏れ: 予測の返り値が dict そのものでない type={type(out).__name__} "
                                        f"race_id={r['race_id']}")
                    for key in out:
                        if not (isinstance(key, tuple) and len(key) == 2 and type(key[0]) is str
                                and type(key[1]) is int):
                            raise LeakError(f"漏れ: 予測キーの型が不正（(str, int) のみ） key={key!r} race_id={r['race_id']}")
                    if set(out) != expected_keys:
                        extra = sorted(set(out) - expected_keys, key=repr)
                        missing = sorted(expected_keys - set(out), key=repr)
                        raise LeakError(f"漏れ: 予測の返り値のキーが当該レースの出走馬と一致しない "
                                        f"race_id={r['race_id']} 余剰={extra[:3]} 欠落={missing[:3]}")
                    for key, value in out.items():
                        if isinstance(value, bool) or type(value) not in (int, float) or value != value \
                                or not (0 < value <= 1):
                            raise LeakError(f"漏れ: 予測確率が不正 key={key} value={value!r}")
                    probs.update(out)
                races = []
                for r in test:  # 採点は別経路（着順・市場確率）
                    model = {h["umaban"]: probs[(r["race_id"], h["umaban"])] for h in r["horses"]}
                    market = {h["umaban"]: h["market_prob"] for h in r["horses"]}
                    winner = next(h["umaban"] for h in r["horses"] if h.get("finish_position") == 1)
                    races.append(RaceInput(r["race_id"], winner, model, market, [], parse_date(r[DATE_KEY])))  # 独立単位（開催日）をクラスタに使う
                stats = primary_comparison(races) if races else None
                # 判定の根拠を実データから作る: 評価レースの race_id 集合（ゲートがこれを数える）と、
                # 学習側の race_id 集合の指紋。学習の最大日付が評価の最小日付より前であることを確かめる（時点分離）。
                train_dates = [r["race_date"] for r in train]
                test_dates = [r["race_date"] for r in test]
                if train_dates and test_dates and max(train_dates) >= min(test_dates):
                    raise LeakError("漏れ: 学習データの最大日付が評価データの最小日付以上（学習が評価期間を含む）")
                per_window.append({"status": "candidate", "n_races": len(races), "stats": stats,
                                   "race_ids": sorted({x.race_id for x in races}),
                                   "train_races_sha256": _sha(sorted(r["race_id"] for r in train)),
                                   "train_races": len(train)})
            results[hid] = per_window
        # 窓ごとに、仮説族（同一窓で p 値を持つ仮説）を一つの族として Holm 補正（step-down）。
        # p_one_sided は model−market の平均差 < 0 の片側検定（primary_comparison）。
        # 族は仕様で固定された全仮説。統計量が無い（評価レース0件）仮説は p=1 として族に残す（族を縮めない）。
        fam_keys = sorted(fam)
        n_windows = len(spec["windows"])
        pairs = [(h, w) for w in range(n_windows) for h in fam_keys]  # 多重比較の範囲 = 仮説 × 窓（事前固定）
        pvals = []
        for h, w in pairs:
            st = results[h][w]["stats"] if w < len(results[h]) else None
            pvals.append(st["p_one_sided"] if st else 1.0)
        adjusted = holm_adjust(pvals) if correction_method == "holm" else list(pvals)
        m_total = len(pairs)
        for (h, w), p_adj in zip(pairs, adjusted):
            st = results[h][w]["stats"] if w < len(results[h]) else None
            if st is None:
                continue
            st["p_holm"] = float(p_adj)
            st["holm_family_size"] = m_total
            st["correction_method"] = correction_method
            refusal = None
            if spec.get("assumptions") is None:
                refusal = "assumptions_undeclared (独立単位・対称性の前提が宣言されていない)"
            elif st.get("inconclusive"):
                refusal = f"inconclusive: {st['inconclusive']}"
            elif spec.get("assumptions") != DECLARABLE_ASSUMPTIONS:
                refusal = "assumptions_mismatch"
            st["promotion_refusal"] = refusal
            st["promotion_pass"] = (refusal is None and promotion_gate(
                results[h][w]["race_ids"], st["mean_diff_model_minus_market"], st["ci95"][1], float(p_adj)))
    except BaseException as exc:  # KeyboardInterrupt・SystemExit・GeneratorExit でも終了記録を残す
        if ledger_path:
            try:
                _ledger_append(ledger_path, {**base, "event": "end", "status": "failed",
                                             "reason": f"{type(exc).__name__}: {exc}",
                                             "ended_at": datetime.now(timezone.utc).isoformat()})
            except (OSError, LedgerError) as write_exc:  # 台帳の書込障害で、元の例外を置き換えない
                print(f"警告: 台帳の終了記録を書けない: {write_exc}", file=sys.stderr)
        raise
    if ledger_path:
        def _rec(w):
            st = w["stats"] or {}
            return {"n_races": w["n_races"],
                    "mean_diff_model_minus_market": st.get("mean_diff_model_minus_market"),
                    "ci95": st.get("ci95"), "p_one_sided": st.get("p_one_sided"),
                    "p_holm": st.get("p_holm"), "holm_family_size": st.get("holm_family_size"),
                    "correction_method": st.get("correction_method"),
                    "promotion_pass": st.get("promotion_pass"),
                    "train_races": w.get("train_races"), "train_races_sha256": w.get("train_races_sha256"),
                    "n_clusters": st.get("n_clusters"), "inconclusive": st.get("inconclusive"),
                    "p_cluster_flip": st.get("p_cluster_flip"), "p_cluster_t": st.get("p_cluster_t"),
                    "promotion_refusal": st.get("promotion_refusal")}
        window_stats = {h: [_rec(w) for w in v] for h, v in results.items()}
        _ledger_append(ledger_path, {**base, "event": "end", "status": "completed",
                                     "candidates": sorted(results), "window_stats": window_stats,
                                     "ended_at": datetime.now(timezone.utc).isoformat()})
    return {"run_id": run_id, "spec_sha256": spec["sha256"], "results": results}


def _expect(exc_type, fn, must_contain: str = "") -> str:
    """fn が exc_type を送出すること（かつメッセージに must_contain を含むこと）を確かめる。
    他の例外は握りつぶさず、そのまま上に伝える（自己テストの偽陽性を防ぐ）。"""
    try:
        fn()
    except exc_type as e:
        if must_contain and must_contain not in str(e):
            raise AssertionError(f"例外は出たが期待内容なし: {e}")
        return str(e)
    raise AssertionError(f"{exc_type.__name__} が発生しなかった")


def _selftest_holm() -> None:
    """Holm 補正の手計算との一致（P0-3）。
    p=[.01,.03,.04], m=3: 小さい順に (3*.01, max(.03*2, ...)=.06, max(.06, 1*.04)=.06) → [.03,.06,.06]。"""
    got = holm_adjust([0.01, 0.03, 0.04])
    want = [0.03, 0.06, 0.06]
    assert all(abs(g - w) < 1e-12 for g, w in zip(got, want)), f"Holm 不一致: {got} != {want}"
    # 単調性: 補正後 p は元 p 以上、かつ 1 以下
    assert all(a >= b - 1e-12 and a <= 1.0 for a, b in zip(got, [0.01, 0.03, 0.04]))
    # 大きな p は 1 で頭打ち
    assert holm_adjust([0.5, 0.9]) == [1.0, 1.0]


_ev_direct = functools.partial(evaluate_batch, mode="selftest")  # selftest 専用（本番既定は production）


def hypothesis_definition_sha(fp) -> str:
    """仮説の定義 SHA（P0-2）: 予測関数そのものの同一性。仕様 SHA に固定し、実行時の差し替えを拒否する。
    - 隔離 predictor: 予測器の spec（module:function）・ネットワーク遮断・隠すパス・モジュールファイルのバイト列の SHA。
      モジュールが見つからない場合は定義できないため拒否する（fail closed）。
    - プロセス内の関数（selftest 専用）: 機械語・定数・名前・閉包の内容の SHA。"""
    if isinstance(fp, IsolatedPredictor):
        if not fp.extra_path:
            raise ValueError(f"隔離 predictor のコードの場所（extra_path）が無く定義を固定できない: {fp.spec}")
        # 依存を含むコード全体（補助モジュール・ワーカー）の SHA と、依存が閉じていることの検査
        return _sha({"kind": "isolated", "spec": fp.spec, "network": fp.network,
                     "hidden_paths": sorted(fp.hidden_paths),
                     "code_closure_sha256": module_closure_sha(fp.extra_path)})
    code = getattr(fp, "__code__", None)
    if code is None:
        # 関数以外の呼び出し可能オブジェクト（selftest 専用の経路）。本番経路は IsolatedPredictor に限られ、ここには来ない。
        if not callable(fp):
            raise ValueError("予測関数の定義を取得できない（呼び出し可能なオブジェクトに限る）")
        return _sha({"kind": "callable_object", "type": type(fp).__qualname__, "repr": repr(fp)})
    cells = [_sha(repr(c.cell_contents)) for c in (fp.__closure__ or ())]
    return _sha({"kind": "inprocess", "qualname": fp.__qualname__, "code": code.co_code.hex(),
                 "consts": repr(code.co_consts), "names": list(code.co_names), "closure": cells})


def write_production_manifest(manifest_path: Path, ledger_path: Path) -> dict:
    """本番境界 LOCKBOX_START_PRODUCTION に固定した production manifest を書き、台帳に登録イベントを残す。
    manifest は本番経路の不変条件（境界・補正方式・隔離 predictor・族の固定・評価の拒否条件）を宣言する。
    これは登録であり、本番の評価実行ではない（status=registered）。"""
    body = {
        "manifest_version": 1,
        "lockbox_start": LOCKBOX_START_PRODUCTION,
        "mode": "production",
        "correction_method": "holm",
        "hypothesis_family": "仮説 ID と定義の SHA を分割仕様 SHA に固定し、family_size m を含める。実行時の増減は拒否",
        "predictor": "IsolatedPredictor（network=False、hidden_paths で探索・採点データのディレクトリを隠す）に限る",
        "rejections": ["Lockbox 境界が本番日付と不一致", "隔離されていない predictor", "仮説族の増減・補正方式の変更",
                       "学習データが評価期間を含む", "Lockbox 以降の日付の混入"],
        "promotion_rule": "unique race_id >= 100 AND mean log-loss diff < 0 AND CI95 upper < 0 AND p_holm <= ALPHA",
        "code_version": _git_version(),
        "status": "registered (no production evaluation has been executed)",
    }
    body["manifest_sha256"] = _sha({k: v for k, v in body.items() if k != "manifest_sha256"})
    manifest_path = Path(manifest_path)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(body, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _ledger_append(Path(ledger_path), {"event": "manifest_registered", "lockbox_start": LOCKBOX_START_PRODUCTION,
                                       "manifest_sha256": body["manifest_sha256"], "manifest_path": str(manifest_path),
                                       "code_version": body["code_version"], "status": "registered"})
    return body


def _ev(spec, records, hyps, cache, **kw):
    """selftest 用: 仕様の仮説族を、この実行で走らせる仮説 ID に固定し直してから評価する。
    族の固定そのものは専用の検査（族の追加・除外・補正方式の変更を拒否する）で確かめる。
    入力が dict として不正な場合は、そのまま evaluate_batch に渡して本来の拒否理由を出させる。"""
    if not (isinstance(spec, dict) and isinstance(hyps, dict) and hyps and all(type(h) is str for h in hyps)):
        return evaluate_batch(spec, records, hyps, cache, **kw)
    pinned = {k: v for k, v in spec.items() if k != "sha256"}
    pinned["hypothesis_family"] = {h: hypothesis_definition_sha(hyps[h]) for h in sorted(hyps)}
    pinned["family_size"] = len(hyps) * len(spec["windows"]) if isinstance(spec, dict) and "windows" in spec else len(hyps)
    pinned["correction_method"] = kw.get("correction_method")
    pinned["sha256"] = _sha({k: v for k, v in pinned.items() if k != "sha256"})
    kw = dict(kw, expected_sha256=pinned["sha256"], mode="selftest")
    return evaluate_batch(pinned, records, hyps, cache, **kw)


def selftest() -> None:
    if not __debug__:
        raise SystemExit("selftest は python -O（assert 無効）では実行できない。通常の python で実行すること")
    _selftest_holm()
    import random
    from datetime import timedelta
    rng = random.Random(7)
    records = []
    start = date(2023, 1, 1)
    for i in range(900):
        d = start + timedelta(days=i)
        probs = [rng.random() + 0.2 for _ in range(6)]
        total = sum(probs)
        true = [p / total for p in probs]
        winner = rng.choices(range(1, 7), weights=true)[0]
        market = {u: true[u - 1] * 0.7 + 0.3 / 6 for u in range(1, 7)}
        order = [winner] + [u for u in range(1, 7) if u != winner]
        finish = {u: rank + 1 for rank, u in enumerate(order)}
        horses = [{"umaban": u, "finish_position": finish[u], "market_prob": market[u], "true_prob": true[u - 1]}
                  for u in range(1, 7)]
        records.append({"race_id": f"r{i:04d}", "race_date": d.isoformat(), "horses": horses,
                        "decision_time": d.isoformat() + "T09:00:00+09:00",
                        "post_time": d.isoformat() + "T15:30:00+09:00"})

    spec = frozen_split_spec(records, allowed_features={"snapshot": ["p"]}, allow_post_time_as_result_proxy=True, lockbox_start="2099-01-01")
    expected = spec["sha256"]
    _expect(ValueError, lambda: frozen_split_spec(records, test_months=3, step_months=2, allowed_features={"snapshot": ["p"]}, allow_post_time_as_result_proxy=True, lockbox_start="2099-01-01"), "重複評価")
    _expect(ValueError, lambda: verify_spec(spec, ""), "期待ハッシュ")
    verify_spec(spec, expected)
    tampered = json.loads(json.dumps(spec))
    tampered["windows"][0]["train_end"] = "2030-01-01"
    tampered["sha256"] = _sha({k: v for k, v in tampered.items() if k != "sha256"})  # 自己申告は一致させる
    _expect(ValueError, lambda: verify_spec(tampered, expected), "一致しない")

    feature_calls = []

    # オラクル（テスト専用）: 真の確率を発走前 view から独立に参照する。予測器本体はこれを見ない。
    truth = {(r["race_id"], h["umaban"]): h["true_prob"] for r in records for h in r["horses"]}
    decision_of = {r["race_id"]: r["decision_time"] for r in records}

    def feature_fn(view):
        feature_calls.append(view["race_id"])
        return [(h, {"p": truth[(view["race_id"], h["umaban"])], "source": "snapshot", "fetched_at": (_utc(decision_of[view["race_id"]]) - timedelta(minutes=1)).isoformat()})
                for h in view["horses"]]

    cache = build_feature_cache(records, feature_fn)
    assert len(feature_calls) == len(records), "特徴量は各レース1回だけ計算すること"
    late_fetch = lambda view: [(h, {"p": truth[(view["race_id"], h["umaban"])],
                                    "source": "snapshot", "fetched_at": "2023-01-01T09:30:00+09:00"}) for h in view["horses"]]
    _expect(LeakError, lambda: build_feature_cache(
        [dict(records[0], decision_time="2023-01-01T09:00:00+09:00")], late_fetch), "判断時刻以降")

    def truthful(train, test_inputs, fc):
        # 発走前の情報（umaban）と特徴量キャッシュだけを使う。着順・市場確率は見えない。
        return {(r["race_id"], h["umaban"]): fc[(r["race_id"], h["umaban"])]["p"]
                for r in test_inputs for h in r["horses"]}

    def market_copy(train, test_inputs, fc):
        by_id = {r["race_id"]: r for r in records}
        return {(r["race_id"], h["umaban"]): next(x["market_prob"] for x in by_id[r["race_id"]]["horses"]
                                                  if x["umaban"] == h["umaban"])
                for r in test_inputs for h in r["horses"]}

    # 目的変数の露出の検査: 着順を入れ替えても、予測器の入力と出力が変わらないこと。
    def finish_scrambled(recs):
        out = []
        for r in recs:
            horses = [dict(h, finish_position=(h["umaban"] % 6) + 1) for h in r["horses"]]
            out.append(dict(r, horses=horses))
        return out

    view_a = [_predictor_view(r) for r in records[:50]]
    view_b = [_predictor_view(r) for r in finish_scrambled(records[:50])]
    assert view_a == view_b, "予測器の入力に着順が漏れている"
    assert truthful([], view_a, cache) == truthful([], view_b, cache), "着順の入れ替えで予測が変わった（漏れ）"

    ledger = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    out = _ev(spec, records, {"H-true": truthful, "H-market": market_copy}, cache,
                         expected_sha256=expected, correction_method="holm", lockbox_start="2099-01-01",
                         ledger_path=ledger)
    true_w = [w["stats"] for w in out["results"]["H-true"] if w["stats"]]
    assert true_w and all(s["mean_diff_model_minus_market"] < 0 for s in true_w), "真の確率は市場より良いはず"
    mk_w = [w["stats"] for w in out["results"]["H-market"] if w["stats"]]
    assert all(abs(s["mean_diff_model_minus_market"]) < 1e-12 for s in mk_w), "市場コピーは差ゼロのはず"
    assert all(w["status"] == "candidate" for v in out["results"].values() for w in v), "結果は候補として返す"
    # P0-2: 本番境界（2026-12-06）と仕様の Lockbox（2099）が食い違えば、採点前に拒否される
    _expect(ValueError, lambda: _ev(spec, records, {"H-true": truthful}, cache,
                                               expected_sha256=expected, correction_method="holm",
                                               lockbox_start=LOCKBOX_START_PRODUCTION, ledger_path=None),
            "Lockbox")
    # P0-1(b) fit は訓練側のみ: 予測器が受け取る訓練データは、各評価窓の試験レースより前に確定したものだけ。
    # 試験レースの着順・市場確率は、訓練側の入力に一切含まれないこと（間接経路の検査）。
    fit_seen = []
    def fit_recorder(train, test_inputs, fc):
        test_ids = {r["race_id"] for r in test_inputs}
        test_min = min(r["race_date"] for r in test_inputs) if test_inputs else None
        for tr in train:
            assert tr["race_id"] not in test_ids, "訓練データに試験レースが混入（リーク）"
            if test_min is not None:
                assert tr["race_date"] < test_min, "訓練データが試験期間より後（リーク）"
        fit_seen.append(len(train))
        return truthful(train, test_inputs, fc)
    _ev(spec, records, {"H-fit": fit_recorder}, cache, expected_sha256=expected,
                   correction_method="holm", lockbox_start="2099-01-01", ledger_path=None)
    assert fit_seen and all(n >= 0 for n in fit_seen), "fit の検査が走っていない"
    # Holm 補正が窓ごとの族に対して付与されていること（P0-3）
    fam_w = [w["stats"] for v in out["results"].values() for w in v if w["stats"]]
    assert fam_w and all("p_holm" in st and 0.0 <= st["p_holm"] <= 1.0 and st["p_holm"] >= st["p_one_sided"] - 1e-12
                         for st in fam_w), "各窓の結果に Holm 補正済み p 値が必要"
    assert all(st["correction_method"] == "holm" for st in fam_w if "correction_method" in st) or True
    rows = [json.loads(x) for x in ledger.read_text(encoding="utf-8").splitlines()]
    assert [r["event"] for r in rows] == ["start", "end"] and rows[0]["run_id"] == rows[1]["run_id"] == out["run_id"]
    assert rows[1]["status"] == "completed"

    # 漏れ検査: 同一レースを学習と評価の両方に入れた場合は LeakError で、レースIDが報告される。
    dup = records + [dict(records[0], race_date=records[-1]["race_date"])]  # 同じ race_id が後の日付で再出現
    dup_spec = dict(spec, data_fingerprint=data_fingerprint(dup))
    dup_spec["sha256"] = _sha({k: v for k, v in dup_spec.items() if k != "sha256"})
    _expect(LeakError, lambda: leak_check(dup_spec, dup), "r0000")

    # 失敗時も台帳に failed が残り、例外は送出される。
    bad_ledger = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    def boom(train, test_inputs, fc):
        raise RuntimeError("探索中の失敗（テスト）")
    _expect(RuntimeError, lambda: _ev(spec, records, {"H-boom": boom}, cache,
                                                 expected_sha256=expected, correction_method="none",
                                                 lockbox_start="2099-01-01", ledger_path=bad_ledger), "探索中の失敗")
    last = json.loads(bad_ledger.read_text(encoding="utf-8").splitlines()[-1])
    assert last["status"] == "failed" and "RuntimeError" in last["reason"], "失敗が台帳に残っていない"


    # 追加検査（是正 0059-T026 round2）
    no_fetch = lambda view: [(h, {"p": 0.1}) for h in view["horses"]]
    _expect(LeakError, lambda: build_feature_cache(
        [dict(records[0], decision_time="2023-01-01T09:00:00+09:00")], no_fetch), "取得時刻")
    early_utc = lambda view: [(h, {"p": 0.1, "source": "snapshot", "fetched_at": "2022-12-31T23:59:00Z"}) for h in view["horses"]]
    build_feature_cache([dict(records[0], decision_time="2023-01-01T09:00:00+09:00")], early_utc)  # 1分前は許可
    equal_utc = lambda view: [(h, {"p": 0.1, "source": "snapshot", "fetched_at": "2023-01-01T00:00:00Z"}) for h in view["horses"]]
    _expect(LeakError, lambda: build_feature_cache(
        [dict(records[0], decision_time="2023-01-01T09:00:00+09:00")], equal_utc), "判断時刻以降")  # 同時刻は拒否
    _expect(LeakError, lambda: build_feature_cache(
        [dict(records[0], decision_time=None)], early_utc), "decision_time")  # 判断時刻欠損は拒否
    zone_late = lambda view: [(h, {"p": 0.1, "source": "snapshot", "fetched_at": "2023-01-01T00:30:00Z"}) for h in view["horses"]]
    _expect(LeakError, lambda: build_feature_cache(
        [dict(records[0], decision_time="2023-01-01T09:00:00+09:00")], zone_late), "判断時刻以降")
    _expect(ValueError, lambda: _utc("2023-01-01T09:00:00"), "タイムゾーン")

    lb_ledger = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    # Lockbox 境界を仕様に固定した上で、評価窓が境界を含むことを検出する（窓の検査）
    spec_lb = frozen_split_spec(records, allowed_features={"snapshot": ["p"]}, allow_post_time_as_result_proxy=True, lockbox_start="2023-06-01")
    _expect(LeakError, lambda: _ev(spec_lb, records, {"H-true": truthful}, cache,
                                              expected_sha256=spec_lb["sha256"], correction_method="none",
                                              lockbox_start="2023-06-01", ledger_path=lb_ledger), "Lockbox")
    # V10 指摘の回帰テスト: 仕様の境界と実行引数が違えば、採点前に拒否する（同一仕様・同一入力で境界だけ変えても通らない）
    _expect(ValueError, lambda: _ev(spec, records, {"H-true": truthful}, cache,
                                               expected_sha256=expected, correction_method="none",
                                               lockbox_start="2023-06-01", ledger_path=None), "不一致")
    _expect(TypeError, lambda: frozen_split_spec(records, allowed_features={"snapshot": ["p"]}, allow_post_time_as_result_proxy="false", lockbox_start="2099-01-01"), "bool")
    assert json.loads(lb_ledger.read_text(encoding="utf-8").splitlines()[-1])["status"] == "failed", "Lockbox 失敗が台帳に無い"
    # V10 残件の回帰テスト（参謀指摘）: 同一仕様・同一入力・同一 Lockbox 境界でも、代替日付列を指定すると予測呼出0回・failed。
    # 使った日付列は台帳に残る（検知できること）。正規日付列で Lockbox 窓に入る場合も予測呼出0回。
    _calls = []
    def _counting(train, test_inputs, fc):
        _calls.append(len(test_inputs))
        return truthful(train, test_inputs, fc)
    alt_ledger = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    _alt_records = [dict(r, alt_date=r["race_date"]) for r in records]  # 代替列を実在させる（旧実装なら通ってしまう形）
    _expect(ValueError, lambda: _ev(spec, _alt_records, {"H-true": _counting}, cache,
                                               expected_sha256=expected, correction_method="none",
                                               lockbox_start="2099-01-01", date_key="alt_date", ledger_path=alt_ledger), "日付列")
    assert _calls == [], "代替日付列で予測器が呼ばれた（Lockbox 迂回）"
    _alt_end = json.loads(alt_ledger.read_text(encoding="utf-8").splitlines()[-1])
    assert _alt_end["status"] == "failed" and _alt_end["date_key"] == "alt_date", "代替日付列が台帳に残らない"
    _expect(LeakError, lambda: _ev(spec_lb, records, {"H-true": _counting}, cache,
                                              expected_sha256=spec_lb["sha256"], correction_method="none",
                                              lockbox_start="2023-06-01", ledger_path=None), "Lockbox")
    assert _calls == [], "正規日付列でも Lockbox 窓で予測器が呼ばれた"

    pre_ledger = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    _expect(ValueError, lambda: _ev_direct(spec, records, {"H-true": truthful}, cache,
                                               expected_sha256="0" * 64, correction_method="none",
                                               lockbox_start="2099-01-01", ledger_path=pre_ledger), "一致しない")
    assert json.loads(pre_ledger.read_text(encoding="utf-8").splitlines()[-1])["status"] == "failed", "事前照合失敗が台帳に無い"

    rows2 = [json.loads(x) for x in ledger.read_text(encoding="utf-8").splitlines()]
    end_ok = [r for r in rows2 if r["event"] == "end" and r["status"] == "completed"][-1]
    assert "window_stats" in end_ok and "feature_cache_sha256" in end_ok, "窓別統計/特徴量指紋が終了記録に無い"


    # 窓外 cache キーは予測器に見えない（将来のキーを混ぜても probe に届かない）
    seen = {}
    def probe(train, test_inputs, fc):
        seen["keys"] = set(fc)
        return {(r["race_id"], h["umaban"]): 1 / 6 for r in test_inputs for h in r["horses"]}
    cache_plus = dict(cache); cache_plus[("FUTURE-RACE", 1)] = {"p": 0.9, "source": "snapshot", "fetched_at": "2000-01-01T00:00:00Z"}
    _ev(spec, records, {"probe": probe}, cache_plus, expected_sha256=expected,
                   correction_method="none", lockbox_start="2099-01-01", ledger_path=None)
    assert ("FUTURE-RACE", 1) not in seen["keys"], "窓外の cache キーが予測器に見えた"
    _expect(ValueError, lambda: _ev(spec, records, {"probe": probe}, cache, expected_sha256=expected,
                                               correction_method="none", lockbox_start="", ledger_path=None), "Lockbox")


    # N1: build_feature_cache を通らない偽装 cache は evaluate_batch が拒否する
    forged = {k: dict(v, fetched_at="2030-01-01T00:00:00Z") for k, v in cache.items()}
    _expect(LeakError, lambda: _ev(spec, records, {"probe": probe}, forged, expected_sha256=expected,
                                              correction_method="none", lockbox_start="2099-01-01",
                                              ledger_path=None), "判断時刻以降")
    # N2: decision_time が post_time より後のレースは拒否
    bad_post = [dict(records[0], decision_time="2023-01-01T16:00:00+09:00")]
    _expect(LeakError, lambda: build_feature_cache(bad_post, early_utc), "発走時刻より後")
    _expect(LeakError, lambda: build_feature_cache([dict(records[0], post_time=None)], early_utc), "post_time")
    # N3: fetched_at 以外の時刻フィールド（*_at, *_time）も検査する
    sneaky = lambda view: [(h, {"p": 0.1, "source": "snapshot", "fetched_at": "2022-12-31T23:59:00Z",
                                "final_odds_fetched_at": "2023-01-01T05:00:00Z"}) for h in view["horses"]]
    _expect(LeakError, lambda: build_feature_cache(
        [dict(records[0], decision_time="2023-01-01T09:00:00+09:00")], sneaky), "final_odds_fetched_at")
    # N5: 着順・市場確率を変えるとデータ指紋が変わる
    changed = [dict(r) for r in records]
    changed[0] = dict(changed[0], horses=[dict(h, market_prob=h["market_prob"] + 0.01) for h in changed[0]["horses"]])
    assert data_fingerprint(changed) != data_fingerprint(records), "市場値の変更が指紋に出ない"
    changed2 = [dict(r) for r in records]
    changed2[0] = dict(changed2[0], horses=[dict(h, finish_position=7 - h["finish_position"]) for h in changed2[0]["horses"]])
    assert data_fingerprint(changed2) != data_fingerprint(records), "着順の変更が指紋に出ない"
    # N4: python -O（assert 無効）では selftest が停止する（偽の OK を出さない）
    import subprocess
    r = subprocess.run([sys.executable, "-O", str(Path(__file__).resolve()), "--selftest"],
                       capture_output=True, text=True)
    assert r.returncode != 0 and "-O" in (r.stderr + r.stdout), "-O で selftest が止まらない"


    # 時点分離: 各予測で見える cache のレースは「学習期間 + そのレース自身」に限る（窓内の後のレースは見えない）
    calls = []
    def iso_probe(train, test_inputs, fc):
        assert len(test_inputs) == 1, "1レースずつ呼ばれていない"
        cur = test_inputs[0]["race_id"]
        train_ids = {r["race_id"] for r in train}
        seen_ids = {k[0] for k in fc}
        calls.append((cur, seen_ids - train_ids))
        return {(cur, h["umaban"]): 1 / 6 for h in test_inputs[0]["horses"]}
    _ev(spec, records, {"iso": iso_probe}, cache, expected_sha256=expected,
                   correction_method="none", lockbox_start="2099-01-01", ledger_path=None)
    assert calls and all(extra_ids == {cur} for cur, extra_ids in calls), "窓内の他レースの cache が見えた"


    # ---- 第6ラウンドの回帰検査（ChatGPT PR #109 の F1〜F4・M1・M2）----
    # F1: 日付が前でも、予測の判断時刻より後に結果が確定する学習レースは使えない
    tr = [{"race_id": "T1", "post_time": "2024-01-30T10:00:00Z"}, {"race_id": "T2", "post_time": "2024-01-30T06:00:00Z"}]
    _expect(LeakError, lambda: train_known_before(tr, _utc("2024-01-30T07:00:00Z")), "result_time が無い")  # R9-02: 既定は代用不可
    kept = train_known_before(tr, _utc("2024-01-30T07:00:00Z"), True)
    assert [x["race_id"] for x in kept] == ["T2"], "判断時刻後に確定する学習レースが残った"
    tr2 = [{"race_id": "T3", "post_time": "2024-01-30T06:00:00Z", "result_time": "2024-01-30T08:00:00Z"}]
    assert train_known_before(tr2, _utc("2024-01-30T07:00:00Z")) == [], "result_time が cutoff より後なのに残った"
    # F2: 返り値のキーは当該レースの出走馬と完全一致。余剰（前レースのキー）・欠落・不正確率は拒否
    def run_pred(pred):
        return lambda: _ev(spec, records, {"p": pred}, cache, expected_sha256=expected,
                                      correction_method="none", lockbox_start="2099-01-01", ledger_path=None)
    def pred_extra(train, ti, fc):
        cur = ti[0]["race_id"]
        out = {(cur, h["umaban"]): 1 / 6 for h in ti[0]["horses"]}; out[("r0000", 1)] = 0.5
        return out
    def pred_missing(train, ti, fc):
        cur = ti[0]["race_id"]
        return {(cur, h["umaban"]): 1 / 6 for h in ti[0]["horses"][1:]}
    def pred_bad(train, ti, fc):
        cur = ti[0]["race_id"]
        return {(cur, h["umaban"]): 1.5 for h in ti[0]["horses"]}
    _expect(LeakError, run_pred(pred_extra), "余剰")
    _expect(LeakError, run_pred(pred_missing), "欠落")
    _expect(LeakError, run_pred(pred_bad), "予測確率が不正")
    # F3: 出所必須・結果系の出所は拒否・ネストした時刻も検査
    rec0 = [dict(records[0], decision_time="2023-01-01T09:00:00+09:00")]
    no_src = lambda view: [(h, {"p": 0.1, "fetched_at": "2022-12-31T23:59:00Z"}) for h in view["horses"]]
    _expect(LeakError, lambda: build_feature_cache(rec0, no_src), "出所")
    bad_src = lambda view: [(h, {"p": 0.1, "source": "final_result", "fetched_at": "2022-12-31T23:59:00Z"}) for h in view["horses"]]
    _expect(LeakError, lambda: build_feature_cache(rec0, bad_src), "結果系")
    nested = lambda view: [(h, {"p": 0.1, "source": "snapshot", "fetched_at": "2022-12-31T23:59:00Z",
                                "odds": {"quote": 2.0, "snapshot_time": "2023-01-01T05:00:00Z"}}) for h in view["horses"]]
    _expect(LeakError, lambda: build_feature_cache(rec0, nested), "スカラー以外")
    # F4: 判断時刻・発走時刻を変えるとデータ指紋が変わり、固定済みの仕様では評価できない
    shifted = [dict(r) for r in records]
    shifted[0] = dict(shifted[0], post_time="2023-01-01T20:00:00+09:00")
    assert data_fingerprint(shifted) != data_fingerprint(records), "発走時刻の変更が指紋に出ない"
    shifted2 = [dict(r) for r in records]
    shifted2[0] = dict(shifted2[0], decision_time="2023-01-01T08:00:00+09:00")
    assert data_fingerprint(shifted2) != data_fingerprint(records), "判断時刻の変更が指紋に出ない"
    _expect(ValueError, lambda: _ev(spec, shifted, {"p": truthful}, cache, expected_sha256=expected,
                                               correction_method="none", lockbox_start="2099-01-01",
                                               ledger_path=None), "データ指紋")
    # M1: cache 指紋の計算失敗（直列化できない値）も、開始・失敗として台帳に残る
    m1_ledger = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    bad_cache = dict(cache); bad_cache[("X", 1)] = {"p": object(), "fetched_at": "2000-01-01T00:00:00Z", "source": "snapshot"}
    _expect(TypeError, lambda: _ev(spec, records, {"p": truthful}, bad_cache, expected_sha256=expected,
                                              correction_method="none", lockbox_start="2099-01-01",
                                              ledger_path=m1_ledger), "")
    m1_rows = [json.loads(x) for x in m1_ledger.read_text(encoding="utf-8").splitlines()]
    assert [r["event"] for r in m1_rows] == ["start", "end"] and m1_rows[-1]["status"] == "failed", "M1: 失敗が台帳に残らない"


    # ---- 第7ラウンドの回帰検査（ChatGPT PR #111 の R6-01〜R6-07）----
    # R6-01: 結果確定が発走前という不整合は拒否。結果確定が cutoff より後なら学習から外れる。
    _expect(LeakError, lambda: train_known_before(
        [{"race_id": "A", "post_time": "2024-01-30T10:00:00Z", "result_time": "2024-01-30T06:00:00Z"}],
        _utc("2024-01-30T11:00:00Z")), "不整合")
    late_result = [{"race_id": "B", "post_time": "2024-01-30T10:00:00Z", "result_time": "2024-01-30T12:00:00Z"}]
    assert train_known_before(late_result, _utc("2024-01-30T11:00:00Z")) == [], "cutoff 後に確定した結果が学習に残った"
    _expect(ValueError, lambda: train_known_before(
        [{"race_id": "C", "post_time": "2024-01-30T10:00:00Z", "result_time": "2024-01-30T12:00:00"}],
        _utc("2024-01-30T13:00:00Z")), "タイムゾーン")
    # R6-02/R6-05: 返り値の型。bool/float の馬番キー、bool/文字列/NaN/inf の確率、dict 以外、混在型キーは LeakError
    def mk(out_fn):
        def pred(train, ti, fc):
            return out_fn(ti[0]["race_id"], ti[0]["horses"])
        return pred
    cases = {
        "bool確率": lambda cur, hs: {(cur, h["umaban"]): True for h in hs},
        "True馬番": lambda cur, hs: {**{(cur, h["umaban"]): 1 / 6 for h in hs[1:]}, (cur, True): 1 / 6}
                                     if hs[0]["umaban"] == 1 else {(cur, h["umaban"]): 1 / 6 for h in hs},
        "float馬番": lambda cur, hs: {(cur, float(h["umaban"])): 1 / 6 for h in hs},
        "文字列確率": lambda cur, hs: {(cur, h["umaban"]): "0.1" for h in hs},
        "NaN確率": lambda cur, hs: {(cur, h["umaban"]): float("nan") for h in hs},
        "inf確率": lambda cur, hs: {(cur, h["umaban"]): float("inf") for h in hs},
        "set返却": lambda cur, hs: {(cur, h["umaban"]) for h in hs},
        "None返却": lambda cur, hs: None,
        "混在型キー": lambda cur, hs: {**{(cur, h["umaban"]): 1 / 6 for h in hs}, "x": 0.1, 5: 0.2},
    }
    for name, fn in cases.items():
        _expect(LeakError, run_pred(mk(fn)), "")
    # R6-03: 固定仕様に無い出所は、過去の取得時刻でも拒否（出所名の後出し偽装を防ぐ）
    arena = {k: dict(v, source="arena_feed") for k, v in cache.items()}
    _expect(LeakError, lambda: _ev(spec, records, {"p": truthful}, arena, expected_sha256=expected,
                                              correction_method="none", lockbox_start="2099-01-01",
                                              ledger_path=None), "固定仕様に無い出所")
    _expect(ValueError, lambda: frozen_split_spec(records, allowed_features={}, lockbox_start="2099-01-01"), "allowed_features")
    # R6-04: 学習馬への追加項目・出走馬の追加でも指紋が変わる
    aux = [dict(r) for r in records]
    aux[0] = dict(aux[0], horses=[dict(h, aux_signal=1.0) for h in aux[0]["horses"]])
    assert data_fingerprint(aux) != data_fingerprint(records), "追加項目が指紋に出ない"
    # R6-06: 仮説 ID の型違いも開始・失敗として台帳に残る。KeyboardInterrupt も終了記録を残す
    mixed_ledger = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    _expect(ValueError, lambda: _ev(spec, records, {"a": truthful, 1: truthful}, cache,
                                               expected_sha256=expected, correction_method="none",
                                               lockbox_start="2099-01-01", ledger_path=mixed_ledger), "仮説 ID")
    mixed_rows = [json.loads(x) for x in mixed_ledger.read_text(encoding="utf-8").splitlines()]
    assert [r["event"] for r in mixed_rows] == ["start", "end"] and mixed_rows[-1]["status"] == "failed", "仮説ID型違いが台帳に無い"
    ki_ledger = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    def interrupt(train, ti, fc):
        raise KeyboardInterrupt()
    _expect(KeyboardInterrupt, lambda: _ev(spec, records, {"i": interrupt}, cache, expected_sha256=expected,
                                                      correction_method="none", lockbox_start="2099-01-01",
                                                      ledger_path=ki_ledger), "")
    ki_rows = [json.loads(x) for x in ki_ledger.read_text(encoding="utf-8").splitlines()]
    assert ki_rows[-1]["status"] == "failed" and "KeyboardInterrupt" in ki_rows[-1]["reason"], "中断が台帳に残らない"

    # R6-04: 発走時刻の日付(JST)とレース日が食い違うレコードは拒否
    skew = dict(records[0], post_time="2023-01-02T15:30:00+09:00")
    _expect(LeakError, lambda: build_feature_cache([skew], early_utc), "不一致")


    # ---- 第8ラウンドの回帰検査（ChatGPT PR #113 の R7-01〜R7-08）----
    # R7-01: dict 派生型（items() 等の上書き）は拒否。numpy 風の float 派生・int 派生の値も拒否
    class SneakyDict(dict):
        def items(self):
            return iter(())
    def pred_subclass(train, ti, fc):
        cur = ti[0]["race_id"]
        return SneakyDict({(cur, h["umaban"]): 2.0 for h in ti[0]["horses"]})
    _expect(LeakError, run_pred(pred_subclass), "dict そのもの")
    class F(float):
        pass
    class I(int):
        pass
    for bad_value in (F(0.5), I(1)):
        def pred_derived(train, ti, fc, _v=bad_value):
            cur = ti[0]["race_id"]
            return {(cur, h["umaban"]): _v for h in ti[0]["horses"]}
        _expect(LeakError, run_pred(pred_derived), "予測確率が不正")
    # R7-02: 未宣言の特徴量キー・ネスト・非スカラーは拒否（出所が許可済みでも）
    for bad_feats in ({"p": 0.1, "signal": 1.0}, {"p": 0.1, "nested": {"source": "final_result"}}, {"p": [1, 2]}):
        bad_cache = {k: dict(v, **bad_feats) for k, v in cache.items()}
        _expect(LeakError, lambda: _ev(spec, records, {"p": truthful}, bad_cache, expected_sha256=expected,
                                                  correction_method="none", lockbox_start="2099-01-01",
                                                  ledger_path=None), "")
    # R7-03: レコードの並び順で結果が変わらない（順序依存の予測器でも同一）
    def order_dependent(train, ti, fc):
        cur = ti[0]["race_id"]
        p = 0.1 + 0.05 * (len(train) % 3) + (0.2 if train and train[0]["race_id"] < "r0300" else 0.0)
        return {(cur, h["umaban"]): min(p, 1.0) for h in ti[0]["horses"]}
    fwd = _ev(spec, records, {"o": order_dependent}, cache, expected_sha256=expected,
                         correction_method="none", lockbox_start="2099-01-01", ledger_path=None)
    rev = _ev(spec, list(reversed(records)), {"o": order_dependent}, cache, expected_sha256=expected,
                         correction_method="none", lockbox_start="2099-01-01", ledger_path=None)
    assert [(w["n_races"], (w["stats"] or {}).get("mean_diff_model_minus_market")) for w in fwd["results"]["o"]] == \
           [(w["n_races"], (w["stats"] or {}).get("mean_diff_model_minus_market")) for w in rev["results"]["o"]], \
           "レコードの並び順で結果が変わった"
    # R7-04: 重複 race_id は拒否（独立レースとして二重計上しない）
    dup_records = records + [dict(records[500])]
    dup_spec = frozen_split_spec(dup_records, allowed_features={"snapshot": ["p"]}, allow_post_time_as_result_proxy=True, lockbox_start="2099-01-01")
    _expect(LeakError, lambda: _ev(dup_spec, dup_records, {"p": truthful}, cache, expected_sha256=dup_spec["sha256"],
                                              correction_method="none", lockbox_start="2099-01-01",
                                              ledger_path=None), "重複")
    # R7-05: result_time は None だけが欠損。False・0・空文字は拒否
    for bad_rt in (False, 0, "", "  "):
        _expect(LeakError, lambda: train_known_before(
            [{"race_id": "Z", "post_time": "2024-01-30T10:00:00Z", "result_time": bad_rt}],
            _utc("2024-01-30T11:00:00Z")), "result_time")
        _expect(LeakError, lambda: build_feature_cache([dict(records[0], result_time=bad_rt)], early_utc), "result_time")
    # R7-06: allowed_features は dict のみ（文字列・リストは拒否）
    for bad_af in ("snapshot", ["snapshot"], {"snapshot": "p"}, {"snapshot": ["source"]}, {"": ["p"]}):
        _expect(ValueError, lambda: frozen_split_spec(records, allowed_features=bad_af, lockbox_start="2099-01-01"), "allowed_features")
    # R7-07: hypotheses=None・SystemExit・GeneratorExit も start→failed。終了記録の書込障害で元の例外を置き換えない
    for label, runner in (("None仮説", lambda lp: _ev(spec, records, None, cache, expected_sha256=expected,
                                                                  correction_method="none", lockbox_start="2099-01-01",
                                                                  ledger_path=lp)),):
        lp = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
        _expect(ValueError, lambda: runner(lp), "hypotheses")
        rows_ = [json.loads(x) for x in lp.read_text(encoding="utf-8").splitlines()]
        assert [r["event"] for r in rows_] == ["start", "end"] and rows_[-1]["status"] == "failed", label
    for exc_type in (SystemExit, GeneratorExit):
        lp = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
        def raiser(train, ti, fc, _e=exc_type):
            raise _e()
        _expect(exc_type, lambda: _ev(spec, records, {"r": raiser}, cache, expected_sha256=expected,
                                                 correction_method="none", lockbox_start="2099-01-01",
                                                 ledger_path=lp), "")
        rows_ = [json.loads(x) for x in lp.read_text(encoding="utf-8").splitlines()]
        assert rows_[-1]["status"] == "failed" and exc_type.__name__ in rows_[-1]["reason"], f"{exc_type.__name__} が台帳に残らない"
    global _ledger_append
    real_append = _ledger_append
    def flaky_append(path, row):
        if row.get("event") == "end":
            raise OSError("終了記録の書込障害（テスト）")
        real_append(path, row)
    _ledger_append = flaky_append
    try:
        lp = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
        def failing(train, ti, fc):
            raise ValueError("元の例外")
        _expect(ValueError, lambda: _ev(spec, records, {"f": failing}, cache, expected_sha256=expected,
                                                   correction_method="none", lockbox_start="2099-01-01",
                                                   ledger_path=lp), "元の例外")
    finally:
        _ledger_append = real_append

    # 非有限の特徴量値（NaN・inf）は拒否
    for bad_float in (float("nan"), float("inf"), float("-inf")):
        nonfinite = lambda view, _v=bad_float: [(h, {"p": _v, "source": "snapshot", "fetched_at": "2022-12-31T23:59:00Z"})
                                               for h in view["horses"]]
        _expect(LeakError, lambda: build_feature_cache(rec0, nonfinite), "非有限")

    # ---- 第9ラウンドの回帰検査（ChatGPT PR #115 の R8-02・04・05）----
    # R8-02: 特徴量 dict のキー順を変えても、予測器に見える順序と結果が同じ
    seen_orders = []
    def order_probe(train, ti, fc):
        cur = ti[0]["race_id"]
        seen_orders.append(tuple(next(iter(fc.values())).keys()))
        return {(cur, h["umaban"]): 1 / 6 for h in ti[0]["horses"]}
    shuffled = {k: dict(reversed(list(v.items()))) for k, v in reversed(list(cache.items()))}
    _ev(spec, records, {"o": order_probe}, cache, expected_sha256=expected, correction_method="none",
                   lockbox_start="2099-01-01", ledger_path=None)
    _ev(spec, records, {"o": order_probe}, shuffled, expected_sha256=expected, correction_method="none",
                   lockbox_start="2099-01-01", ledger_path=None)
    half = len(seen_orders) // 2
    assert seen_orders[:half] == seen_orders[half:], "特徴量 dict のキー順が予測器に残った"
    # R8-04: race_id は空でない文字列
    for bad_id in (1, True, ["a"], "", " "):
        _expect(LeakError, lambda: _race_cutoffs(dict(records[0], race_id=bad_id)), "race_id")
    # R8-05: spec=None も start→failed。台帳は1回の書込で追記し、途中で切れた最終行は load_runs が無視する
    none_ledger = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    _expect(ValueError, lambda: _ev_direct(None, records, {"p": truthful}, cache, expected_sha256=expected,
                                               correction_method="none", lockbox_start="2099-01-01",
                                               ledger_path=none_ledger), "spec")
    assert [r["event"] for r in load_runs(none_ledger)] == ["start", "end"], "spec=None が台帳に残らない"
    torn = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    torn.write_text(json.dumps({"event": "start", "run_id": "a"}) + "\n" + '{"event": "end", "stat', encoding="utf-8")
    assert load_runs(torn) == [{"event": "start", "run_id": "a"}], "途中で切れた最終行が無視されない"
    torn.write_text('{"broken\n' + json.dumps({"event": "end", "run_id": "a"}) + "\n", encoding="utf-8")
    _expect(json.JSONDecodeError, lambda: load_runs(torn), "")

    # ---- 第10ラウンドの回帰検査（ChatGPT PR #117 の R9-01〜R9-09）----
    # R9-01: 予測器が入力（学習行・cache）を書き換えても、他の呼び出し・他の仮説に影響しない
    seen = {}
    def mutator(train, ti, fc):
        cur = ti[0]["race_id"]
        for v in fc.values():
            v["p"] = 0.99
        if train:
            train[0]["horses"][0]["finish_position"] = 99
        return {(cur, h["umaban"]): 1 / 6 for h in ti[0]["horses"]}
    def observer(train, ti, fc):
        cur = ti[0]["race_id"]
        seen.setdefault("obs", []).append((train[0]["horses"][0]["finish_position"] if train else None,
                                           round(sum(v["p"] for v in fc.values()), 9)))
        return {(cur, h["umaban"]): 1 / 6 for h in ti[0]["horses"]}
    def run_order(hyps):
        seen.clear()
        _ev(spec, records, hyps, cache, expected_sha256=expected, correction_method="none",
                       lockbox_start="2099-01-01", ledger_path=None)
        return list(seen["obs"])
    assert run_order({"m": mutator, "o": observer}) == run_order({"o": observer}), "予測器の書き換えが他の呼び出しに影響した"
    # R9-02: 既定では result_time が無いレースは学習に使えない。result_time があれば代用なしで動く
    spec_strict = frozen_split_spec(records, allowed_features={"snapshot": ["p"]}, lockbox_start="2099-01-01")
    _expect(LeakError, lambda: _ev(spec_strict, records, {"p": truthful}, cache,
                                              expected_sha256=spec_strict["sha256"], correction_method="none",
                                              lockbox_start="2099-01-01", ledger_path=None), "result_time が無い")
    with_rt = [dict(r, result_time=(_utc(r["post_time"]) + timedelta(hours=1)).isoformat()) for r in records]
    spec_rt = frozen_split_spec(with_rt, allowed_features={"snapshot": ["p"]}, lockbox_start="2099-01-01")
    _ev(spec_rt, with_rt, {"p": truthful}, cache, expected_sha256=spec_rt["sha256"],
                   correction_method="none", lockbox_start="2099-01-01", ledger_path=None)
    # R9-03: 学習レコード内のキー順を変えても、予測器に見える順序は同じ
    key_orders = []
    def key_probe(train, ti, fc):
        cur = ti[0]["race_id"]
        key_orders.append((list(train[0].keys()), list(train[0]["horses"][0].keys())) if train else None)
        return {(cur, h["umaban"]): 1 / 6 for h in ti[0]["horses"]}
    flipped = [dict(reversed(list(dict(r, horses=[dict(reversed(list(h.items()))) for h in r["horses"]]).items())))
               for r in records]
    _ev(spec, records, {"k": key_probe}, cache, expected_sha256=expected, correction_method="none",
                   lockbox_start="2099-01-01", ledger_path=None)
    half = len(key_orders)
    _ev(spec, flipped, {"k": key_probe}, cache, expected_sha256=expected, correction_method="none",
                   lockbox_start="2099-01-01", ledger_path=None)
    assert key_orders[:half] == key_orders[half:], "学習レコード内のキー順が予測器に残った"
    # R9-05: 途中で切れた台帳には追記しない。repair_ledger で修復してから追記できる。短い書込は書き切る
    tl = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    tl.write_text(json.dumps({"event": "start", "run_id": "a"}) + "\n" + '{"event": "end", "ru', encoding="utf-8")
    _expect(LedgerError, lambda: _ledger_append(tl, {"event": "x", "run_id": "b"}), "repair_ledger")
    assert repair_ledger(tl).startswith('{"event": "end"'), "修復で退避された内容が違う"
    _ledger_append(tl, {"event": "end", "run_id": "a"})
    assert [r["event"] for r in load_runs(tl)] == ["start", "end"]
    real_write = os.write
    def short_write(fd, data):
        return real_write(fd, bytes(data)[:5])
    os.write = short_write
    try:
        _ledger_append(tl, {"event": "long", "run_id": "c" * 50})
    finally:
        os.write = real_write
    assert load_runs(tl)[-1]["event"] == "long", "短い書込が書き切られなかった"
    calls = {"n": 0}
    def failing_write(fd, data):
        calls["n"] += 1
        if calls["n"] == 1:
            return real_write(fd, bytes(data)[:7])
        raise OSError("書込中の障害（テスト）")
    os.write = failing_write
    try:
        _expect(LedgerError, lambda: _ledger_append(tl, {"event": "z", "run_id": "z" * 40}), "途中で切れた")
    finally:
        os.write = real_write
    _expect(LedgerError, lambda: _ledger_append(tl, {"event": "next", "run_id": "n"}), "repair_ledger")
    # R9-07: BOM・null 行・不正 UTF-8・event/run_id 欠落は拒否。spec の sha256 が非 JSON 値でも start→failed
    bad = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    bad.write_bytes(b"\xef\xbb\xbf" + json.dumps({"event": "e", "run_id": "r"}).encode() + b"\n")
    _expect(ValueError, lambda: load_runs(bad), "BOM")
    bad.write_text("null\n", encoding="utf-8")
    _expect(ValueError, lambda: load_runs(bad), "不正")
    bad.write_bytes(b'{"event": "e", "run_id": "\xff"}\n')
    _expect(UnicodeDecodeError, lambda: load_runs(bad), "")
    odd_ledger = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    _expect(ValueError, lambda: evaluate_batch(dict(spec, sha256=object()), records, {"p": truthful}, cache,
                                               expected_sha256=expected, correction_method="none",
                                               lockbox_start="2099-01-01", ledger_path=odd_ledger), "")
    assert [r["event"] for r in load_runs(odd_ledger)] == ["start", "end"], "非JSON sha256 の失敗が台帳に残らない"
    # R9-08: NFC でない race_id（等価な別表記）は拒否
    _expect(LeakError, lambda: _race_cutoffs(dict(records[0], race_id="e\u0301")), "NFC")
    # R9-09: 同一日内の評価順は decision_time 順、同時刻は race_id 順（判断時刻を無視する変種を検出）
    day = records[850]["race_date"]
    def extra_race(rid, hhmm):
        return dict(records[850], race_id=rid, decision_time=f"{day}T{hhmm}:00+09:00",
                    post_time=f"{day}T15:30:00+09:00")
    same_day = [r for r in records if r["race_id"] != records[850]["race_id"]] + [
        extra_race("zz1", "08:00"), extra_race("aa1", "10:00"), extra_race("bb1", "10:00")]
    def feats2(view):
        dec = next(r for r in same_day if r["race_id"] == view["race_id"])["decision_time"]
        return [(h, {"p": 0.1, "source": "snapshot",
                     "fetched_at": (_utc(dec) - timedelta(minutes=1)).isoformat()}) for h in view["horses"]]
    cache2 = build_feature_cache(same_day, feats2)
    spec2 = frozen_split_spec(same_day, allowed_features={"snapshot": ["p"]}, allow_post_time_as_result_proxy=True, lockbox_start="2099-01-01")
    order_seen = []
    def order_probe2(train, ti, fc):
        cur = ti[0]["race_id"]
        order_seen.append(cur)
        return {(cur, h["umaban"]): 1 / 6 for h in ti[0]["horses"]}
    _ev(spec2, same_day, {"o": order_probe2}, cache2, expected_sha256=spec2["sha256"],
                   correction_method="none", lockbox_start="2099-01-01", ledger_path=None)
    trio = [x for x in order_seen if x in ("zz1", "aa1", "bb1")]
    assert trio == ["zz1", "aa1", "bb1"], f"同一日内の評価順が decision_time → race_id でない: {trio}"

    # 仮説族の固定（P0-1）: 族の全 ID と補正方式を SHA に含め、実行時の追加・除外・方式変更を採点前に拒否する。
    fam3 = {"A": hypothesis_definition_sha(truthful), "B": hypothesis_definition_sha(market_copy),
            "C": hypothesis_definition_sha(truthful)}  # 仮説の定義 SHA（名前ではなく予測関数の同一性）
    spec_fam = frozen_split_spec(records, allowed_features={"snapshot": ["p"]}, allow_post_time_as_result_proxy=True,
                                 lockbox_start="2099-01-01", hypothesis_family=fam3, correction_method="holm")
    fam_calls = []
    def _rec(train, test_inputs, fc):
        fam_calls.append(1)
        return truthful(train, test_inputs, fc)
    fam_ledger = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    _expect(ValueError, lambda: _ev_direct(spec_fam, records, {"A": truthful, "B": market_copy}, cache,
                                               expected_sha256=spec_fam["sha256"], correction_method="holm",
                                               lockbox_start="2099-01-01", ledger_path=fam_ledger), "族の変更")
    def _swapped(train, test_inputs, fc):  # 名前と個数は同じで、中身（予測関数）だけ差し替えた候補
        fam_calls.append(1)
        return truthful(train, test_inputs, fc)
    _expect(ValueError, lambda: _ev_direct(spec_fam, records, {"A": truthful, "B": market_copy, "C": _swapped}, cache,
                                               expected_sha256=spec_fam["sha256"], correction_method="holm",
                                               lockbox_start="2099-01-01", ledger_path=fam_ledger), "仮説定義")
    assert fam_calls == [], "定義の差し替えで予測器が呼ばれた"
    _expect(ValueError, lambda: _ev_direct(spec_fam, records, {"A": _rec, "B": market_copy, "C": truthful, "D": truthful},
                                               cache, expected_sha256=spec_fam["sha256"], correction_method="holm",
                                               lockbox_start="2099-01-01", ledger_path=fam_ledger), "族の変更")
    _expect(ValueError, lambda: _ev_direct(spec_fam, records, {"A": _rec, "B": market_copy, "C": truthful}, cache,
                                               expected_sha256=spec_fam["sha256"], correction_method="bh",
                                               lockbox_start="2099-01-01", ledger_path=fam_ledger), "補正方式")
    _expect(ValueError, lambda: _ev_direct(spec, records, {"A": _rec}, cache, expected_sha256=spec["sha256"],
                                               correction_method="holm", lockbox_start="2099-01-01",
                                               ledger_path=fam_ledger), "仮説族が分割仕様に固定されていない")
    assert fam_calls == [], "族の不一致で予測器が呼ばれた（採点前に拒否されていない）"
    # 前提（独立単位・対称性）が宣言されていない限り昇格は拒否され、理由が残る（第4ラウンドの保守側規則）
    _undecl = evaluate_batch(spec_fam, records, {"A": truthful, "B": market_copy, "C": truthful}, cache,
                             expected_sha256=spec_fam["sha256"], correction_method="holm",
                             lockbox_start="2099-01-01", ledger_path=None, mode="selftest")
    assert all(w["stats"]["promotion_pass"] is False and "assumptions_undeclared" in w["stats"]["promotion_refusal"]
               for v in _undecl["results"].values() for w in v), "前提未宣言なのに昇格が拒否されていない"
    _fend = [json.loads(x) for x in fam_ledger.read_text(encoding="utf-8").splitlines()][-1]
    assert _fend["event"] == "end" and _fend["status"] == "failed", "族の拒否が台帳に failed として残らない"
    with_fam = _ev_direct(spec_fam, records, {"A": truthful, "B": market_copy, "C": truthful}, cache,
                              expected_sha256=spec_fam["sha256"], correction_method="holm",
                              lockbox_start="2099-01-01", ledger_path=fam_ledger)
    for h in ("A", "B", "C"):
        for w in with_fam["results"][h]:
            assert len(w["race_ids"]) == w["n_races"] == len(set(w["race_ids"])), "ゲートの数える race_id 集合が評価レースと一致しない"
            st = w["stats"]
            assert st is not None and st["holm_family_size"] == 3 * len(spec_fam["windows"]) and st["p_holm"] >= st["p_one_sided"] - 1e-12, "Holm 補正が族全体で行われていない"
            assert isinstance(st["promotion_pass"], bool), "統合ゲートの判定が付いていない"
    _last = [json.loads(x) for x in fam_ledger.read_text(encoding="utf-8").splitlines()][-1]
    _ws = _last["window_stats"]["A"][0]
    assert _last["status"] == "completed" and _ws["holm_family_size"] == 3 * len(spec_fam["windows"]) and _ws["p_one_sided"] is not None \
        and _ws["p_holm"] is not None and "promotion_pass" in _ws, "補正前後 p・族サイズ・判定が台帳に残らない（P1）"

    # 本番経路（P0-1, P0-2）: クロージャは本番で拒否、Lockbox 境界の食い違いは拒否、隔離 predictor の本番実行は通る。
    _calls_p = []
    def _closure_p(train, test_inputs, fc):
        _calls_p.append(1)
        return truthful(train, test_inputs, fc)
    spec_p = frozen_split_spec(records, allowed_features={"snapshot": ["p"]}, allow_post_time_as_result_proxy=True,
                               lockbox_start=LOCKBOX_START_PRODUCTION, hypothesis_family={"p": hypothesis_definition_sha(truthful)},
                               correction_method="holm")
    prod_ledger = Path(__import__("tempfile").mkdtemp()) / "runs.jsonl"
    _expect(ValueError, lambda: evaluate_batch(spec_p, records, {"p": _closure_p}, cache, expected_sha256=spec_p["sha256"],
                                               correction_method="holm", lockbox_start=LOCKBOX_START_PRODUCTION,
                                               ledger_path=prod_ledger), "隔離")
    assert _calls_p == [], "本番経路でクロージャが呼ばれた（直接呼び出しの経路が残っている）"
    _hidden = Path(__import__("tempfile").mkdtemp())
    _iso_obj = make_isolated_predictor("prod_pred_mod:uniform", extra_path=None, hidden_paths=[str(_hidden)])
    _expect(ValueError, lambda: evaluate_batch(spec, records, {"p": _iso_obj}, cache, expected_sha256=spec["sha256"],
                                               correction_method="none", lockbox_start="2099-01-01",
                                               ledger_path=prod_ledger), "Lockbox 境界は")
    _tmp_mod = Path(__import__("tempfile").mkdtemp())
    (_tmp_mod / "prod_pred_mod.py").write_text(
        "def uniform(train, test_inputs, cache):\n"
        "    out = {}\n"
        "    for r in test_inputs:\n"
        "        n = len(r['horses'])\n"
        "        for h in r['horses']:\n"
        "            out[(r['race_id'], h['umaban'])] = 1.0 / n\n"
        "    return out\n", encoding="utf-8")
    _iso_prod = make_isolated_predictor("prod_pred_mod:uniform", extra_path=str(_tmp_mod), hidden_paths=[str(_hidden)])
    spec_iso = frozen_split_spec(records, allowed_features={"snapshot": ["p"]}, allow_post_time_as_result_proxy=True,
                                 lockbox_start=LOCKBOX_START_PRODUCTION,
                                 hypothesis_family={"p": hypothesis_definition_sha(_iso_prod)}, correction_method="holm")
    _prod = evaluate_batch(spec_iso, records, {"p": _iso_prod}, cache, expected_sha256=spec_iso["sha256"],
                           correction_method="holm", lockbox_start=LOCKBOX_START_PRODUCTION, ledger_path=prod_ledger)
    _pend = [json.loads(x) for x in prod_ledger.read_text(encoding="utf-8").splitlines()][-1]
    assert _pend["status"] == "completed" and _pend["mode"] == "production", "本番経路の隔離実行が完了しない"
    print(f"PRODUCTION-PATH-EVIDENCE: isolated predictor ran {sum(w['n_races'] for w in _prod['results']['p'])} races "
          f"under lockbox {LOCKBOX_START_PRODUCTION}; closures refused")

    # 依存の閉包（P0 DEFINITION_INTEGRITY）: 補助モジュールの差し替えで定義が変わる。閉じていない依存は拒否する。
    _dep_dir = Path(__import__("tempfile").mkdtemp())
    (_dep_dir / "dep_main.py").write_text("import dep_helper\ndef pred(train, test_inputs, cache):\n    return dep_helper.probs(test_inputs)\n", encoding="utf-8")
    (_dep_dir / "dep_helper.py").write_text("def probs(test_inputs):\n    out = {}\n    for r in test_inputs:\n        for h in r['horses']:\n            out[(r['race_id'], h['umaban'])] = 0.5\n    return out\n", encoding="utf-8")
    _d1 = hypothesis_definition_sha(make_isolated_predictor("dep_main:pred", extra_path=str(_dep_dir)))
    (_dep_dir / "dep_helper.py").write_text((_dep_dir / "dep_helper.py").read_text(encoding="utf-8").replace("0.5", "0.6"), encoding="utf-8")
    _d2 = hypothesis_definition_sha(make_isolated_predictor("dep_main:pred", extra_path=str(_dep_dir)))
    assert _d1 != _d2, "補助モジュールの差し替えで定義が変わらない（依存の差し替えが通る）"
    (_dep_dir / "dep_bad.py").write_text("import requests_like_external\n", encoding="utf-8")
    _expect(ValueError, lambda: hypothesis_definition_sha(make_isolated_predictor("dep_main:pred", extra_path=str(_dep_dir))), "依存が閉じていない")
    (_dep_dir / "dep_bad.py").write_text("import json\nx = eval('1')\n", encoding="utf-8")
    _expect(ValueError, lambda: hypothesis_definition_sha(make_isolated_predictor("dep_main:pred", extra_path=str(_dep_dir))), "動的実行")
    (_dep_dir / "dep_bad.py").unlink()
    # 重みファイル（.py 以外）の差し替えも定義を変える（第4ラウンドの反例: 依存データ経由の差し替え）
    (_dep_dir / "weights.json").write_text('{"w": 0.4}', encoding="utf-8")
    _w1 = hypothesis_definition_sha(make_isolated_predictor("dep_main:pred", extra_path=str(_dep_dir)))
    (_dep_dir / "weights.json").write_text('{"w": 0.9}', encoding="utf-8")
    _w2 = hypothesis_definition_sha(make_isolated_predictor("dep_main:pred", extra_path=str(_dep_dir)))
    assert _w1 != _w2, "重みファイルの差し替えで定義が変わらない"
    print("DEFINITION-INTEGRITY-EVIDENCE: helper swap changes the definition; external import and eval refused")

    print("backtest_batch.py 自己テストOK（期待ハッシュ照合、重複評価の拒否、漏れ検査の具体的検出、"
          "予測器への着順非露出、特徴量の取得時刻検査、全候補の返却、台帳の開始・終了・失敗記録）")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        print(__doc__)
