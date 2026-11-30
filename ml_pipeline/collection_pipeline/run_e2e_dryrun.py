#!/usr/bin/env python3
"""run-e2e-dryrun: collection_pipeline全体(db+phase_windows+dispatcher+phase_fetchers+
shutuba_parser)を、実際に検証済みのHTML構造(モックfetch_fn経由)で結合して動かす
ドライランE2Eテスト。持ち主依頼「SQLite状態管理・fetched_at<post_time監査・
安全スキップ(SKIPPED_STALE)・ドライランE2E」の確認用。

netkeibaへの実アクセスは行わない(fetch_fnは.cache/_shutuba_probe_*.htmlを返すモック)。
このfixtureは発走済みレースのページのため、オッズ欄が常にプレースホルダ("---.-")になっている
→ Phase3でSAFETY_SKIP_MAX_MISSING_ODDS_RATIO(全馬欠損=欠損率100%)に引っかかり、
SKIPPED_STALEになるのが「正しい」結果
(=安全装置が正しく働いていることの証明。バグではない)。
"""
from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db  # noqa: E402
import phase_windows  # noqa: E402
from dispatcher import run_dispatch_cycle  # noqa: E402
from phase_fetchers import make_fetch_phase_fn  # noqa: E402


def main() -> None:
    cache_dir = Path(__file__).resolve().parent.parent / ".cache"
    probe_html = (cache_dir / "_shutuba_probe_202608050611.html").read_text(
        encoding="utf-8", errors="ignore"
    )

    def mock_fetch(url: str) -> str:
        return probe_html

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "e2e_test.db"
        conn = db.connect(db_path)
        snap_dir = Path(tmp) / "snapshots"
        fetch_phase_fn = make_fetch_phase_fn(mock_fetch, snapshot_dir=snap_dir)

        # 実在するrace_id(202608050611、実HTML検証に使ったもの)を、ドライラン用に
        # 「あと7日で発走する」という架空の近未来post_timeで登録する(discoveryは別途必要、
        # 本ファイルはdispatcher以降の挙動確認が目的のため)。
        now = datetime(2026, 11, 30, 0, 0)
        post_time = now + timedelta(days=7)
        db.upsert_race(conn, "202608050611", post_time.date().isoformat(),
                        post_time=post_time.isoformat(), grade="G1")

        # 発走5分前まで時刻を進め、Phase1〜3cまで全フェーズが一括で実行される状況を作る
        just_before_race = post_time - timedelta(minutes=5)
        summary = run_dispatch_cycle(conn, just_before_race, fetch_phase_fn=fetch_phase_fn)

        print(f"[dispatch結果] processed={summary['processed']}")
        print(f"[dispatch結果] errors={[(r, p, e) for r, p, e in summary['errors']]}")
        print(f"[dispatch結果] skipped_stale={summary['skipped_stale']}")
        print(f"[dispatch結果] finalized_ok={summary['finalized_ok']}")

        # Phase1・Phase2は成功するはず(静的データ・枠順データは出馬表に常にある、odds欠損とは無関係)
        assert ("202608050611", "phase1") in summary["processed"], summary
        assert ("202608050611", "phase2") in summary["processed"], summary
        print("E2E: Phase1・Phase2が成功することを確認")

        # Phase3a/b/cはこのfixture(オッズ非公開状態)では安全スキップされ、
        # 最終的にSKIPPED_STALEで確定するはず
        assert "202608050611" in summary["skipped_stale"], (
            f"オッズ欠損fixtureなのにSKIPPED_STALEにならなかった: {summary}"
        )
        assert "202608050611" not in summary["finalized_ok"], summary
        print("E2E: Phase3でのオッズ欠損検知→SKIPPED_STALE確定(安全装置)を確認")

        # fetch_auditにfetched_at<post_timeの監査ログが記録されており、リーク検知が
        # 発火していない(=正常に発走前取得として記録された)ことを確認
        audit_rows = conn.execute(
            "SELECT phase, ok, lead_time_sec FROM fetch_audit WHERE race_id='202608050611' "
            "ORDER BY id"
        ).fetchall()
        assert len(audit_rows) == 5, f"5フェーズ全ての監査ログがあるはず: {len(audit_rows)}"
        assert all(r["lead_time_sec"] > 0 for r in audit_rows), (
            "全ての取得が発走時刻より前(lead_time_sec>0)であるはず(リーク無し)"
        )
        print(f"E2E: fetch_audit 5件全てfetched_at<post_time(リーク無し)を確認 "
              f"(lead_time_sec={[r['lead_time_sec'] for r in audit_rows]})")

        # スナップショットJSONが実際に保存されていること(生HTMLは保存しない方針を維持)
        saved_files = sorted(p.name for p in snap_dir.glob("*.json"))
        assert saved_files == [
            "202608050611_phase1.json", "202608050611_phase2.json",
            "202608050611_phase3a.json", "202608050611_phase3b.json", "202608050611_phase3c.json",
        ], saved_files
        print(f"E2E: 5フェーズ分のスナップショットJSONが保存されたことを確認: {saved_files}")

        conn.close()

    print("\ncollection_pipeline/run_e2e_dryrun.py E2EドライランテストすべてOK")


if __name__ == "__main__":
    main()
