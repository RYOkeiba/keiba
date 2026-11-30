#!/usr/bin/env python3
"""phase-fetchers: dispatcher.pyのFetchPhaseFnを実データ(shutuba.html)で実装する。

設計方針(2026-11-30、実HTML検証(Subagent委任)に基づく実装):
- Phase1/Phase2は出馬表(shutuba.html)の取得+パース(shutuba_parser.fetch_shutuba_snapshot)
  がそのまま使える(静的データ・枠順確定データの両方が同じページに載っている、実HTML確認済み)。
  取得結果はスナップショットとして`.cache/collection/snapshots/{race_id}_{phase}.json`に保存する
  (生HTMLは保存しない方針を継続、パース結果のみ保持。fetch_historical_results.pyと同じ思想)。
- Phase3(直前スナップショット)は同じページを再取得するだけだが、ここでは
  config.pyの安全スキップ閾値(SAFETY_SKIP_MAX_MISSING_ODDS_RATIO・
  SAFETY_SKIP_MAX_MISSING_WEIGHT_RATIO)を適用する。オッズ欠損率が閾値を
  超えていれば(取消/除外等で正常値が取れない馬が多い)ok=Falseを返し、
  dispatcher.run_dispatch_cycleの既存ロジックでphase3c失敗→SKIPPED_STALE確定に
  つながる(古いデータで無理に推論しない、という既存方針をそのまま使う)。
  2026-11-30修正: 当初は「1頭でもオッズ欠損があればスキップ」だったが、
  取消1頭だけでレース全体がスキップされる問題が見つかったため、馬体重欠損と
  同じ比率方式に統一した。
- 本番利用のための discovery(「今週末どのレースが対象か」を見つける処理)は
  このファイルの範囲外(別途必要、下記「既知の制約」参照)。

## 既知の制約(2026-11-30時点、持ち主へ報告済みの想定)
Subagentによる実HTML調査で、2026-12-05以降の日付は
`db.netkeiba.com/race/list/{date}/`にまだ対象race_idが1件も現れないことが
判明した(出走登録がまだ公開されていないため)。つまり、discoveryで
「本当に未来の」race_idを見つける手段は、このセッションではまだ確立できていない。
本ファイルの各fetch関数自体は実HTML構造に基づいて正しく実装されているが、
実際の本番運用を始めるには、出走登録が何日前に公開されるのか(4日前では
まだ早すぎる可能性がある)を別途確認し、discoveryのタイミングをconfig.pyの
PHASE1_LEAD_DAYS等と整合させる必要がある。
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))

import config  # noqa: E402
from shutuba_parser import fetch_shutuba_snapshot  # noqa: E402

SNAPSHOT_DIR = Path(__file__).resolve().parent.parent / ".cache" / "collection" / "snapshots"


def save_snapshot(race_id: str, phase: str, snapshot: dict, snapshot_dir: Path = SNAPSHOT_DIR) -> Path:
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    path = snapshot_dir / f"{race_id}_{phase}.json"
    path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def check_safety_skip(horses: list[dict]) -> str | None:
    """config.pyの安全スキップ閾値を適用する。問題があれば理由文字列、無ければNoneを返す。

    オッズ欠損判定(2026-11-30修正、最終レビューで発覚): 当初は1頭でもオッズ欠損が
    あれば即スキップしていたが、取消・除外馬が1頭いるだけで出走馬全体が安全スキップ
    されてしまう問題があった。馬体重欠損と同じ「比率の上限」方式(
    SAFETY_SKIP_MAX_MISSING_ODDS_RATIO)に統一し、取消1頭程度は許容する。
    """
    if not horses:
        return "出走馬データが0件(取得失敗の疑い)"
    n_missing_odds = sum(1 for h in horses if h.get("odds") is None)
    missing_odds_ratio = n_missing_odds / len(horses)
    if missing_odds_ratio > config.SAFETY_SKIP_MAX_MISSING_ODDS_RATIO:
        return (
            f"オッズ欠損率{missing_odds_ratio:.1%}が閾値{config.SAFETY_SKIP_MAX_MISSING_ODDS_RATIO:.1%}超"
            f"({n_missing_odds}/{len(horses)}頭、取消/除外等で非公開の疑い)"
        )
    n_missing_weight = sum(1 for h in horses if h.get("body_weight") is None)
    missing_ratio = n_missing_weight / len(horses)
    if missing_ratio > config.SAFETY_SKIP_MAX_MISSING_WEIGHT_RATIO:
        return (
            f"馬体重欠損率{missing_ratio:.1%}が閾値{config.SAFETY_SKIP_MAX_MISSING_WEIGHT_RATIO:.1%}超"
        )
    return None


def make_fetch_phase_fn(fetch_fn, snapshot_dir: Path = SNAPSHOT_DIR):
    """dispatcher.run_dispatch_cycleへ注入するFetchPhaseFnを作る。
    fetch_fnはscripts/fetch_netkeiba.fetch相当(本番ではそれを渡す、自己テストではモック)。
    """

    def fetch_phase(race_row: dict, phase: str) -> dict:
        try:
            snapshot = fetch_shutuba_snapshot(race_row["race_id"], fetch_fn)
        except Exception as e:  # noqa: BLE001 — dispatcher側で捕捉されるがここでも明示する
            return {"ok": False, "complete": False, "error": f"取得/解析失敗: {e}"}

        save_snapshot(race_row["race_id"], phase, snapshot, snapshot_dir)

        if phase in ("phase3a", "phase3b", "phase3c"):
            skip_reason = check_safety_skip(snapshot.get("horses", []))
            if skip_reason:
                return {"ok": False, "complete": False, "error": skip_reason}

        return {"ok": True, "complete": True, "error": None}

    return fetch_phase


if __name__ == "__main__":
    import tempfile

    cache_dir = Path(__file__).resolve().parent.parent / ".cache"
    probe_html = (Path(__file__).resolve().parent / "fixtures" / "_shutuba_probe_202608050611.html").read_text(
        encoding="utf-8", errors="ignore"
    )

    def mock_fetch_normal(url):
        return probe_html

    with tempfile.TemporaryDirectory() as tmp:
        snap_dir = Path(tmp) / "snapshots"
        fetch_phase = make_fetch_phase_fn(mock_fetch_normal, snapshot_dir=snap_dir)

        # Phase1: 正常系(オッズ欠損があってもphase1/2では安全スキップ判定をしない)
        result1 = fetch_phase({"race_id": "202608050611"}, "phase1")
        assert result1 == {"ok": True, "complete": True, "error": None}, result1
        assert (snap_dir / "202608050611_phase1.json").exists(), "スナップショットが保存されていない"
        saved = json.loads((snap_dir / "202608050611_phase1.json").read_text(encoding="utf-8"))
        assert saved["grade"] == "G1" and len(saved["horses"]) == 18
        print("make_fetch_phase_fn(phase1): 正常系でok=True・スナップショット保存を確認")

        # Phase3a: このfixtureはオッズが全馬(18/18)プレースホルダ(未公開扱い)なので、
        # 欠損率100%>閾値20%により安全スキップされるはず
        result3a = fetch_phase({"race_id": "202608050611"}, "phase3a")
        assert result3a["ok"] is False, result3a
        assert "オッズ欠損" in result3a["error"], result3a
        print(f"make_fetch_phase_fn(phase3a): オッズ未公開を検知して安全スキップ(ok=False)を確認: "
              f"{result3a['error']}")

        # 取得自体が失敗するケース(例外)でもdispatcherを止めない形で返す
        def mock_fetch_error(url):
            raise RuntimeError("HTTP 500(擬似ネットワーク障害)")

        fetch_phase_err = make_fetch_phase_fn(mock_fetch_error, snapshot_dir=snap_dir)
        result_err = fetch_phase_err({"race_id": "202608050611"}, "phase1")
        assert result_err["ok"] is False and "擬似ネットワーク障害" in result_err["error"]
        print("make_fetch_phase_fn: 取得失敗時も例外を外に漏らさずok=Falseで返すことを確認")

    # check_safety_skip: オッズ全頭正常ならNone(安全)を返すことも確認
    ok_horses = [{"odds": 3.5, "body_weight": 480} for _ in range(10)]
    assert check_safety_skip(ok_horses) is None, "全頭正常ならNone(スキップ不要)のはず"
    print("check_safety_skip: 正常系ではNone(安全スキップ不要)を返すことを確認")

    # 回帰テスト(2026-11-30、最終レビューで発見): 取消・除外馬1頭程度のオッズ欠損は
    # 許容し(馬体重欠損と同じ比率上限方式)、レース全体を安全スキップしないことを確認
    one_scratch_horses = [{"odds": 3.5, "body_weight": 480} for _ in range(17)] + \
        [{"odds": None, "body_weight": None}]  # 18頭中1頭だけ取消(欠損率5.6%)
    assert check_safety_skip(one_scratch_horses) is None, (
        "取消1頭程度(欠損率20%以下)は許容されるはず(レース全体をスキップしない)"
    )
    print("check_safety_skip: 取消馬1頭程度のオッズ欠損ではレース全体を安全スキップしないことを確認"
          "(2026-11-30修正、以前は1頭でもスキップしていた)")

    mostly_missing_odds_horses = [{"odds": None, "body_weight": 480} for _ in range(15)] + \
        [{"odds": 3.5, "body_weight": 480} for _ in range(3)]  # 18頭中15頭欠損(83%、未公開状態相当)
    reason = check_safety_skip(mostly_missing_odds_horses)
    assert reason is not None and "オッズ欠損率" in reason, (
        f"オッズが大部分欠損(未公開相当)の場合は依然スキップされるはず: {reason}"
    )
    print(f"check_safety_skip: オッズが大部分欠損(未公開相当)の場合は依然安全スキップすることを確認: {reason}")

    missing_weight_horses = [{"odds": 3.5, "body_weight": 480} for _ in range(8)] + \
        [{"odds": 3.5, "body_weight": None} for _ in range(2)]  # 20%欠損(閾値と同値)
    assert check_safety_skip(missing_weight_horses) is None, (
        "欠損率が閾値ちょうど(20%)なら許容(超えた場合のみスキップ)のはず"
    )
    missing_weight_horses2 = missing_weight_horses + [{"odds": 3.5, "body_weight": None}]  # 閾値超
    assert check_safety_skip(missing_weight_horses2) is not None, "閾値超過時はスキップ理由を返すはず"
    print("check_safety_skip: 馬体重欠損率が閾値(20%)を超えた場合のみ安全スキップすることを確認")

    print("collection_pipeline/phase_fetchers.py 自己テストすべてOK")
