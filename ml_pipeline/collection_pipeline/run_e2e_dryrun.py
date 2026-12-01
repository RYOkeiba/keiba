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
import config  # noqa: E402
import phase_windows  # noqa: E402
import discovery  # noqa: E402
from dispatcher import run_dispatch_cycle  # noqa: E402
from phase_fetchers import make_fetch_phase_fn  # noqa: E402


def main() -> None:
    cache_dir = Path(__file__).resolve().parent.parent / ".cache"
    probe_html = (Path(__file__).resolve().parent / "fixtures" / "_shutuba_probe_202608050611.html").read_text(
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
        now = config.now_jst().replace(microsecond=0)  # 実時刻基準(fetched_atが実時刻のため固定日付だと将来壊れる)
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

    run_discovery_e2e(cache_dir, probe_html)

    print("\ncollection_pipeline/run_e2e_dryrun.py E2EドライランテストすべてOK")


def run_discovery_e2e(cache_dir: Path, probe_html: str) -> None:
    """discovery→dispatch(Phase1〜3)を実HTML fixtureで通す(ネットワーク不要のモックfetch)。
    一覧fixtureは実取得した2026-12-06の一覧(G1チャンピオンC 15:40)。日付は実時刻の翌日へ
    URL側で合わせ、発走時刻はfixtureの15:40のまま(=未来)。"""
    from dispatcher import run_full_cycle
    list_html = (Path(__file__).resolve().parent / "fixtures" / "_racelist_race_20261206.html").read_text(encoding="utf-8", errors="ignore")
    now = config.now_jst().replace(microsecond=0)
    tomorrow = (now + timedelta(days=1)).strftime("%Y%m%d")
    fetched_urls: list[str] = []

    def mock_fetch(url: str) -> str:
        fetched_urls.append(url)
        if "race_list_sub.html" in url:
            return list_html if f"kaisai_date={tomorrow}" in url else ""
        return probe_html

    with tempfile.TemporaryDirectory() as tmp:
        conn = db.connect(Path(tmp) / "disc_e2e.db")
        fetch_phase_fn = make_fetch_phase_fn(mock_fetch, snapshot_dir=Path(tmp) / "snap")

        # [1] discovery: 出走登録済みの直近レースを自動取得してDB登録(race_idはHTML由来のみ)
        s1 = run_full_cycle(conn, now, fetch_phase_fn=fetch_phase_fn, list_fetch_fn=mock_fetch)
        # fixtureのrace_idは2026年固定のため、実時刻が2026年以外だと年一致で弾かれる(実行年依存)
        assert s1["discovery"]["ran"] and "202607040211" in s1["discovery"]["registered"], s1["discovery"]
        row = conn.execute("SELECT * FROM races WHERE race_id='202607040211'").fetchone()
        assert row["grade"] == "G1" and row["post_time"].endswith("T15:40:00") and row["basho"] == "中京", dict(row)
        print(f"E2E[discovery]: 直近レースID自動取得 -> {row['race_id']} {row['grade']} {row['post_time']}")

        # [2] Phase1〜3タイミング判定: 発走7日以上前でないので、まず今(発走まで1日)の時点で
        # 実行すべきフェーズだけが走る(Phase3a/b/cは発走直前窓のため未実行)
        done_now = sorted(p for r, p in s1["processed"] if r == "202607040211")
        post_time = datetime.fromisoformat(row["post_time"])
        expected = sorted(phase_windows.due_phases(now, post_time, "G1", set()))
        assert done_now == expected, (done_now, expected)
        assert "phase3c" not in done_now, done_now
        print(f"E2E[タイミング]: 発走{(post_time-now).total_seconds()/3600:.1f}時間前に実行されたフェーズ={done_now}"
              f"(phase_windows判定と一致、Phase3cは未実行)")

        # [3] 直後の再実行ではdiscoveryは6時間間隔で走らず、二重取得も起きない(冪等)
        n_list = sum("race_list_sub" in u for u in fetched_urls)
        s2 = run_full_cycle(conn, now + timedelta(minutes=5), fetch_phase_fn=fetch_phase_fn, list_fetch_fn=mock_fetch)
        assert not s2["discovery"]["ran"] and not s2["processed"], s2
        assert sum("race_list_sub" in u for u in fetched_urls) == n_list
        print("E2E[冪等]: 5分後の再実行はdiscovery非実行・フェーズ二重実行なしを確認")

        # [4] SQLite記録 + 全監査行がfetched_at<post_time
        audits = conn.execute("SELECT fetched_at, post_time, lead_time_sec, ok FROM fetch_audit WHERE race_id='202607040211'").fetchall()
        assert audits and all(a["ok"] == 1 for a in audits), [dict(a) for a in audits]
        assert all(datetime.fromisoformat(a["fetched_at"]) < datetime.fromisoformat(a["post_time"]) and a["lead_time_sec"] > 0
                   for a in audits)
        st = conn.execute("SELECT phase1_status, phase2_status FROM races WHERE race_id='202607040211'").fetchone()
        print(f"E2E[SQLite/リーク監査]: fetch_audit {len(audits)}件すべて fetched_at<post_time、状態={dict(st)}")

        # [5] 発走済みレース(now>=post_time)は登録されない(事後予想の禁止)
        conn2 = db.connect(Path(tmp) / "disc_late.db")
        late_now = datetime.fromisoformat(row["post_time"]) + timedelta(minutes=1)
        late_ymd = late_now.strftime("%Y%m%d")
        d3 = discovery.discover(conn2, late_now, lambda u: list_html if f"kaisai_date={late_ymd}" in u else "", lookahead_days=0)
        assert "202607040211" in d3["ignored_past"] and "202607040211" not in d3["registered"], d3
        # 同じ一覧には発走前の別レースも載るため、登録件数ではなく対象レースIDで判定する
        print("E2E[発走済み]: 発走後の一覧に載るレースは登録されない(ignored_past)ことを確認")
        conn.close(); conn2.close()


if __name__ == "__main__":
    main()
