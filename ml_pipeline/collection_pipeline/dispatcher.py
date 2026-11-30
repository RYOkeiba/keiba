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

✅ discovery(2026-11-30実装): `discovery.py`が race.netkeiba.com の開催日一覧
(race_list_sub.html)から出走登録済みの未来の対象レース(G1〜G3・JRA)だけを登録する
(当て推量のrace_id生成はしない)。`run_full_cycle`がdiscovery→dispatchを1回で実行する。
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import db  # noqa: E402
import discovery  # noqa: E402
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
        if not config.is_target_race(race_row.get("grade")):
            # 2026-11-30修正(最終レビューで発覚): config.is_target_race()が
            # 定義されていたのにdispatcher/dbのどこからも呼ばれておらず、
            # G1_G3モードでの対象限定が実質効いていなかった。discoveryが
            # 未実装の現時点では実害が無いが、discovery実装後に備えて
            # ここで明示的にフィルタする。
            continue
        post_time = datetime.fromisoformat(race_row["post_time"])
        done = db.get_done_phases(race_row)

        due = phase_windows.due_phases(now, post_time, race_row.get("grade"), done)
        phase3c_failed_this_cycle = False

        for phase in due:
            try:
                result = fetch_phase_fn(race_row, phase)
            except Exception as e:  # noqa: BLE001 — 1レースの失敗で全体のdispatchを止めない
                result = {"ok": False, "complete": False, "error": str(e)}
            # fetched_atはフェッチ完了後の実時刻を使う(2026-11-30修正: 以前はnow引数=
            # スケジューラ呼び出し時刻を使っていたが、実際の取得完了時刻を反映していなかった)
            fetched_at = config.now_jst()

            try:
                db.record_fetch_audit(
                    conn, race_row["race_id"], phase, fetched_at, post_time,
                    ok=result.get("ok", False), error=result.get("error"),
                )
            except AssertionError as e:
                # 2026-11-30修正(最終レビューで発覚・再現確認済みのバグ):
                # record_fetch_auditはfetched_at<post_timeをassertで強制するが、
                # cronが発走時刻を過ぎて実行された場合(遅延・長時間停止後の再起動等)、
                # これが素のAssertionErrorとしてrun_dispatch_cycle全体を中断させ、
                # そのレースが以後ずっとpendingに取り残される致命的なバグだった。
                # assertに頼らず、発走後到達を明示的にSKIPPED_STALEとして確定し、
                # 他のレース・フェーズの処理は継続する(1レースの異常で全体を止めない方針
                # を監査ログの実装漏れで破っていた)。
                summary["errors"].append((race_row["race_id"], phase, f"発走後到達によりスキップ: {e}"))
                db.mark_final_status(conn, race_row["race_id"], "SKIPPED_STALE")
                summary["skipped_stale"].append(race_row["race_id"])
                break  # このレースの残りのフェーズ(due内の以降の要素)は処理しない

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


def run_full_cycle(
    conn, now: datetime, fetch_phase_fn: FetchPhaseFn = default_fetch_phase,
    list_fetch_fn: Callable[[str], str] = _default_netkeiba_fetch,
) -> dict:
    """discovery(未来の対象レースを発見しDB登録、6時間間隔)→dispatch(今実行すべきフェーズ)を
    1回で実行する。discoveryが失敗してもdispatchは続行する(既登録レースの収集を止めない)。"""
    try:
        disc = discovery.discover(conn, now, list_fetch_fn)
    except Exception as e:  # noqa: BLE001
        disc = {"ran": False, "registered": [], "ignored_past": [], "ignored_nontarget": [],
                "errors": [("discovery", str(e))]}
    summary = run_dispatch_cycle(conn, now, fetch_phase_fn=fetch_phase_fn)
    summary["discovery"] = disc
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
        # 2026-11-30追加(最終レビューで発覚した指摘3の回帰テスト): デフォルトのG1_G3モードでは
        # grade=None(未重賞)のレースは対象外のはず
        db.upsert_race(conn, "race_non_target", "2026-12-06", post_time=post_time.isoformat(), grade=None)

        # race_okは全フェーズ成功、race_skipはphase3cだけ失敗するモック
        def mock_fetch(race_row, phase):
            assert race_row["race_id"] != "race_non_target", (
                "対象外(grade=None、G1_G3モード)のレースはfetch_phase_fnを呼ばれないはず"
            )
            if race_row["race_id"] == "race_skip" and phase == "phase3c":
                return {"ok": False, "complete": False, "error": "馬体重が一部未発表"}
            return {"ok": True, "complete": True}

        now_before_race = post_time - timedelta(minutes=5)  # 全フェーズの時刻を過ぎている
        summary = run_dispatch_cycle(conn, now_before_race, fetch_phase_fn=mock_fetch)

        assert not any(rid == "race_non_target" for rid, _ in summary["processed"]), summary
        print("run_dispatch_cycle: config.is_target_race()によるgrade絞り込みが"
              "dispatch経路で効くことを確認(2026-11-30修正)")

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
        assert active_after == {"race_non_target"}, (
            "race_ok・race_skipはfinal_statusが確定してactiveから外れるはず。"
            "race_non_targetは対象外フィルタで一度も処理されないため、永久にpending"
            f"(これは意図通りの挙動): 残存={active_after}"
        )
        print("run_dispatch_cycle: final_status確定後、対象だった2レースはactiveから除外"
              "(対象外の1レースはフィルタにより永久pendingで残る)ことを確認")

        # 冪等性: 確定後に同じサイクルを再実行しても何も起きない(対象の2レースは既にactiveでないため、
        # race_non_targetは依然activeだが対象外フィルタで常にスキップされ、副作用は無い)はず
        summary2 = run_dispatch_cycle(conn, now_before_race, fetch_phase_fn=mock_fetch)
        assert summary2 == {"processed": [], "skipped_stale": [], "finalized_ok": [], "errors": []}, summary2
        print("run_dispatch_cycle(2回目、冪等性): 確定済み・対象外レースに対しては"
              "何も実行されないことを確認")

        # 安全スキップされたレースの監査ログにerrorが記録されているか確認
        audit = conn.execute(
            "SELECT * FROM fetch_audit WHERE race_id='race_skip' AND phase='phase3c'"
        ).fetchone()
        assert audit["ok"] == 0 and audit["error"] == "馬体重が一部未発表"
        print("fetch_audit: 安全スキップの原因(error)が監査ログに残ることを確認")

        conn.close()

    # 回帰テスト(2026-11-30、最終レビューで発見・再現されたバグ): cronが発走時刻を
    # 過ぎてから実行された場合(長時間停止後の再起動等)、record_fetch_auditの
    # assertがそのままAssertionErrorとして外に漏れ、run_dispatch_cycle全体が
    # 中断していた(他レースも処理されず、対象レースはpendingのまま残り続ける)。
    # 修正後は、そのレースをSKIPPED_STALEとして確定し、他のレース・フェーズは
    # 正常に処理を継続できることを確認する。
    with tempfile.TemporaryDirectory() as tmp2:
        db_path2 = Path(tmp2) / "test_late.db"
        conn2 = db.connect(db_path2)

        # record_fetch_auditは実際の取得完了時刻(config.now_jst())を使うため(2026-11-30修正、
        # 指摘2対応)、post_timeは「本物の現在時刻」より前に設定する必要がある
        # (合成のnowパラメータだけでは再現できない、実時刻を基準にする)。
        late_post_time = config.now_jst() - timedelta(hours=1)
        db.upsert_race(conn2, "race_late", late_post_time.date().isoformat(),
                        post_time=late_post_time.isoformat(), grade="G3")
        db.upsert_race(conn2, "race_normal", late_post_time.date().isoformat(),
                        post_time=late_post_time.isoformat(), grade="G3")

        def mock_fetch_always_ok(race_row, phase):
            return {"ok": True, "complete": True}

        # 発走時刻を過ぎた時点でdispatchが走った状況を再現する(cronの長時間停止後の再起動等)
        summary_late = run_dispatch_cycle(conn2, config.now_jst(), fetch_phase_fn=mock_fetch_always_ok)

        assert "race_late" in summary_late["skipped_stale"], (
            f"発走後到達のレースはSKIPPED_STALEになるはず(クラッシュしないはず): {summary_late}"
        )
        assert "race_normal" in summary_late["skipped_stale"], (
            "同サイクル内の他レースも同じ理由でSKIPPED_STALEになるが、"
            f"例外で処理が止まらず最後まで実行されるはず: {summary_late}"
        )
        print(f"run_dispatch_cycle(発走後到達、回帰テスト): クラッシュせず両レースとも"
              f"SKIPPED_STALEで確定することを確認: {summary_late['skipped_stale']}")

        conn2.close()

    print("collection_pipeline/dispatcher.py 自己テストすべてOK")
