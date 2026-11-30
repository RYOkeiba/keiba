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

✅ 実装状況(2026-11-30更新): Subagent委任での実HTML調査(race.netkeiba.com/race/shutuba.html、
2026-11-22の実在レース2件)に基づき、`shutuba_parser.py`(パーサ)・`phase_fetchers.py`
(安全スキップ判定込みのFetchPhaseFn実装)を追加した。Phase1〜Phase3は全て同じ
shutuba.htmlを再取得する設計(構造は共通、実HTML確認済み)。Phase3a/b/cでは
config.pyの安全スキップ閾値(オッズ欠損・馬体重欠損率)を適用する。

⚠️ 既知の制約: 「本当に未来の」race_idをdiscoveryする手段(出走登録が何日前に
公開されるか)はこのセッションでは未確認(2026-12-05以降の全日付で0件だった、
phase_fetchers.pyのdocstring参照)。したがって本番運用を始める前に、
出走登録の公開タイミングを別途実データで確認し、discoveryロジック(本ファイルの
範囲外、別途必要)を実装すること。
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db  # noqa: E402
import phase_windows  # noqa: E402
from phase_fetchers import make_fetch_phase_fn  # noqa: E402

FetchPhaseFn = Callable[[dict, str], dict]  # (race_row, phase_name) -> {"ok": bool, "complete": bool, "error": str|None}


def _default_netkeiba_fetch(url: str) -> str:
    """本番用のHTTP取得関数(遅延import: このモジュールの他の自己テストが
    ネットワーク不要なまま動くようにする)。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "scripts"))
    from fetch_netkeiba import fetch  # noqa: E402
    return fetch(url)


default_fetch_phase: FetchPhaseFn = make_fetch_phase_fn(_default_netkeiba_fetch)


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
