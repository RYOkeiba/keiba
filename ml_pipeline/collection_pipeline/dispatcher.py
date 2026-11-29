#!/usr/bin/env python3
"""dispatcher: 現在時刻とDB状態から「今実行すべきフェーズ」を判定し、取得関数を呼ぶ。

設計方針(持ち主依頼「開催日・発走時刻表から各フェーズを自動スケジューリングできる
CLI/オーケストレーター」「直前フェーズ失敗時は古いオッズで無理に推論せず安全スキップ」):
- 5分おきcron(GitHub Actions)から呼ばれる前提。1回の呼び出しで、今が実行時刻を
  過ぎている全レース・全フェーズをまとめて処理する(冪等: 既に完了したフェーズは
  phase_windows.due_phasesが対象から外すので、何度呼んでも安全)。
- Phase3c(直前オッズ軽量更新、発走10分前)が失敗/不完全だった場合、そのレースは
  final_status="SKIPPED_STALE"として確定し、以後のdispatchループから除外される
  (=それ以上の推論・利用を行わない、という意思表示。古いデータを使い続けない)。

⚠️ 実装状況(2026-11-29): 本ファイルはディスパッチの判定ロジック本体であり、
実際にnetkeiba/JRAへアクセスしてPhase1〜3のデータを取得・パースする関数
(fetch_phase_fn)は未実装(呼び出し側が注入する前提、自己テストはモックで行う)。
Phase1(静的データ)・Phase2(枠順確定)はrace.netkeiba.com/race/shutuba.html等の
**事前**ページを対象とするが、このページの構造は本セッションでは実HTML検証を
行っていない(fetch_historical_results.pyのrace.netkeiba.com/race/result.htmlとは
別ページ)。実装時は必ず実際の直近レースのshutuba.htmlを取得して構造を確認してから
パーサを書くこと(本セッションでのresult.html検証と同じ手順を踏む。
当て推量のセレクタは書かない)。
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db  # noqa: E402
import phase_windows  # noqa: E402

FetchPhaseFn = Callable[[dict, str], dict]  # (race_row, phase_name) -> {"ok": bool, "complete": bool, "error": str|None}


def default_fetch_phase(race_row: dict, phase: str) -> dict:
    """本物のネットワーク取得関数(未実装、プレースホルダ)。
    実装時はここでphase1_baseline.py/phase2_confirmed.py/phase3_snapshot.pyの
    各fetch関数を呼び分ける。
    """
    raise NotImplementedError(
        f"phase={phase}の実データ取得はまだ実装していません"
        "(実HTML検証後に phase1_baseline.py 等へ実装すること)"
    )


def run_dispatch_cycle(
    conn, now: datetime, fetch_phase_fn: FetchPhaseFn = default_fetch_phase
) -> dict:
    """アクティブな(final_statusが未確定の)全レースについて、今実行すべきフェーズを
    判定し、fetch_phase_fnを呼んで結果をDBに記録する。1回の呼び出しが1 dispatchサイクル。
    """
    summary = {"processed": [], "skipped_stale": [], "finalized_ok": [], "errors": []}

    for race_row in db.get_active_races(conn):
        if not race_row.get("post_time"):
            continue  # Phase1未実施で発走時刻が未登録(discovery/Phase1の責務、対象外)
        post_time = datetime.fromisoformat(race_row["post_time"])
        done = db.get_done_phases(race_row)

        due = phase_windows.due_phases(now, post_time, race_row.get("grade"), done)
        phase3c_failed_this_cycle = False

        for phase in due:
            try:
                result = fetch_phase_fn(race_row, phase)
            except Exception as e:  # noqa: BLE001 — 1レースの失敗で全体のdispatchを止めない
                result = {"ok": False, "complete": False, "error": str(e)}
            db.record_fetch_audit(
                conn, race_row["race_id"], phase, now, post_time,
                ok=result.get("ok", False), error=result.get("error"),
            )
            success = result.get("ok", False) and result.get("complete", True)
            db.mark_phase_status(conn, race_row["race_id"], phase, "done" if success else "failed")
            if success:
                summary["processed"].append((race_row["race_id"], phase))
                done.add(phase)
            else:
                summary["errors"].append((race_row["race_id"], phase, result.get("error")))
                if phase == "phase3c":
                    phase3c_failed_this_cycle = True

        if phase3c_failed_this_cycle:
            db.mark_final_status(conn, race_row["race_id"], "SKIPPED_STALE")
            summary["skipped_stale"].append(race_row["race_id"])
        elif "phase3c" in done:
            db.mark_final_status(conn, race_row["race_id"], "ok")
            summary["finalized_ok"].append(race_row["race_id"])

    return summary


if __name__ == "__main__":
    import tempfile
    from datetime import timedelta

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "test.db"
        conn = db.connect(db_path)

        post_time = datetime(2026, 12, 6, 15, 40)
        db.upsert_race(conn, "race_ok", "2026-12-06", post_time=post_time.isoformat(), grade="G1")
        db.upsert_race(conn, "race_skip", "2026-12-06", post_time=post_time.isoformat(), grade="G2")

        # race_okは全フェーズ成功、race_skipはphase3cだけ失敗するモック
        def mock_fetch(race_row, phase):
            if race_row["race_id"] == "race_skip" and phase == "phase3c":
                return {"ok": False, "complete": False, "error": "馬体重が一部未発表"}
            return {"ok": True, "complete": True}

        now_before_race = post_time - timedelta(minutes=5)  # 全フェーズの時刻を過ぎている
        summary = run_dispatch_cycle(conn, now_before_race, fetch_phase_fn=mock_fetch)

        assert ("race_ok", "phase3c") in summary["processed"], summary
        assert "race_ok" in summary["finalized_ok"], (
            f"全フェーズ成功したレースはfinal_status=okで確定するはず: {summary}"
        )
        assert "race_skip" in summary["skipped_stale"], (
            f"Phase3c失敗のレースは安全スキップされるはず: {summary}"
        )
        assert ("race_skip", "phase3c", "馬体重が一部未発表") in summary["errors"], summary
        print(f"run_dispatch_cycle(1回目): finalized_ok={summary['finalized_ok']} "
              f"skipped_stale={summary['skipped_stale']}")

        active_after = {r["race_id"] for r in db.get_active_races(conn)}
        assert active_after == set(), (
            "両レースともfinal_statusが確定したので、activeから外れるはず"
            f"(残存: {active_after})"
        )
        print("run_dispatch_cycle: final_status確定後は両レースともactiveから除外されることを確認")

        # 冪等性: 確定後に同じサイクルを再実行しても何も起きない(activeが空なので)はず
        summary2 = run_dispatch_cycle(conn, now_before_race, fetch_phase_fn=mock_fetch)
        assert summary2 == {"processed": [], "skipped_stale": [], "finalized_ok": [], "errors": []}, summary2
        print("run_dispatch_cycle(2回目、冪等性): 確定済みレースに対しては何も実行されないことを確認")

        # 安全スキップされたレースの監査ログにerrorが記録されているか確認
        audit = conn.execute(
            "SELECT * FROM fetch_audit WHERE race_id='race_skip' AND phase='phase3c'"
        ).fetchone()
        assert audit["ok"] == 0 and audit["error"] == "馬体重が一部未発表"
        print("fetch_audit: 安全スキップの原因(error)が監査ログに残ることを確認")

        conn.close()

    print("collection_pipeline/dispatcher.py 自己テストすべてOK")
