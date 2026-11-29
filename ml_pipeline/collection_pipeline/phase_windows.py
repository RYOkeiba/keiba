#!/usr/bin/env python3
"""phase-windows: レースの発走時刻・等級から、各フェーズを実行すべき時刻を計算する。

設計方針(config.pyのPhase2タイミング定数の根拠を参照): 「いつ実行するか」の計算を
dispatcher.pyのループ本体から分離し、単体でテスト可能にする(時刻計算は間違いやすいため)。
全てnaive(タイムゾーン無し)datetimeで扱う前提。実運用ではJST固定の前提で統一すること
(netkeiba・JRAの公表はすべて日本時間)。
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import config


def compute_phase1_window(post_time: datetime) -> dict[str, datetime]:
    """事前ベース収集(静的データ)の実行時刻。"""
    primary = (post_time - timedelta(days=config.PHASE1_LEAD_DAYS)).replace(
        hour=config.PHASE1_HOUR, minute=0, second=0, microsecond=0
    )
    catchup = (post_time - timedelta(days=config.PHASE1_CATCHUP_LEAD_DAYS)).replace(
        hour=config.PHASE1_HOUR, minute=0, second=0, microsecond=0
    )
    return {"primary": primary, "catchup": catchup}


def compute_phase2_windows(post_time: datetime, grade: str | None) -> dict[str, datetime]:
    """枠順・条件確定収集の実行時刻。G1は木曜午後、土曜施行は金曜朝、日曜施行は土曜朝
    (config.pyの根拠コメント参照)。該当しない曜日(平日開催等)は前日同時刻にフォールバックする。
    """
    race_weekday = post_time.weekday()  # Mon=0 ... Sun=6

    if grade == "G1":
        target_weekday, primary_hour = config.PHASE2_G1_WEEKDAY, config.PHASE2_G1_HOUR
    elif race_weekday == 5:  # 土曜施行
        target_weekday, primary_hour = config.PHASE2_SAT_RACE_WEEKDAY, config.PHASE2_SAT_RACE_HOUR
    elif race_weekday == 6:  # 日曜施行
        target_weekday, primary_hour = config.PHASE2_SUN_RACE_WEEKDAY, config.PHASE2_SUN_RACE_HOUR
    else:
        target_weekday, primary_hour = None, config.PHASE2_SAT_RACE_HOUR

    if target_weekday is not None:
        days_back = (race_weekday - target_weekday) % 7
        primary_date = post_time.date() - timedelta(days=days_back)
        primary = datetime.combine(primary_date, time(primary_hour, 0))
    else:
        # 平日開催等の想定外ケースは前日同時刻へのフォールバック(ガード、取りこぼし防止)
        primary = (post_time - timedelta(days=1)).replace(
            hour=primary_hour, minute=0, second=0, microsecond=0
        )

    guaranteed = (post_time - timedelta(days=config.PHASE2_GUARANTEED_LEAD_DAYS)).replace(
        hour=config.PHASE2_GUARANTEED_HOUR, minute=0, second=0, microsecond=0
    )
    return {"primary": primary, "guaranteed": guaranteed}


def compute_phase3_windows(post_time: datetime) -> dict[str, datetime]:
    """直前スナップショットの実行時刻(本試行・リトライ・直前オッズ軽量更新)。"""
    return {
        "3a": post_time - timedelta(minutes=config.PHASE3A_MINUTES_BEFORE),
        "3b": post_time - timedelta(minutes=config.PHASE3B_MINUTES_BEFORE),
        "3c": post_time - timedelta(minutes=config.PHASE3C_MINUTES_BEFORE),
    }


PHASE_ORDER = ["phase1", "phase2", "phase3a", "phase3b", "phase3c"]


def due_phases(now: datetime, post_time: datetime, grade: str | None, done_phases: set[str]) -> list[str]:
    """now時点で実行時刻を過ぎているが、まだdone_phasesに記録されていないフェーズを
    PHASE_ORDERの順で返す(dispatcher.pyがこの順にDBへ記録・フェッチ関数を呼ぶ想定)。
    """
    p1, p2, p3 = (
        compute_phase1_window(post_time),
        compute_phase2_windows(post_time, grade),
        compute_phase3_windows(post_time),
    )
    due_at = {
        "phase1": p1["primary"],
        "phase2": p2["primary"],
        "phase3a": p3["3a"],
        "phase3b": p3["3b"],
        "phase3c": p3["3c"],
    }
    return [name for name in PHASE_ORDER if name not in done_phases and now >= due_at[name]]


if __name__ == "__main__":
    # 自己テスト: 2026-12-06(日)発走15:40のレースを例に、各フェーズの時刻を検証する
    post_time = datetime(2026, 12, 6, 15, 40)  # 日曜日

    p1 = compute_phase1_window(post_time)
    assert p1["primary"] == datetime(2026, 12, 2, 9, 0), p1  # 4日前=水曜09:00
    assert p1["catchup"] == datetime(2026, 12, 4, 9, 0), p1  # 2日前=金曜09:00
    print(f"compute_phase1_window: primary={p1['primary']} catchup={p1['catchup']}")

    # G1の場合: 木曜(12/3)午後15:00が主軸のはず
    p2_g1 = compute_phase2_windows(post_time, grade="G1")
    assert p2_g1["primary"] == datetime(2026, 12, 3, 15, 0), p2_g1
    assert p2_g1["guaranteed"] == datetime(2026, 12, 5, 18, 0), p2_g1  # 前日18:00
    print(f"compute_phase2_windows(G1、日曜発走): primary={p2_g1['primary']}(木曜午後)")

    # 非G1・日曜施行の場合: 土曜(12/5)朝09:00が主軸のはず
    p2_sun = compute_phase2_windows(post_time, grade="G3")
    assert p2_sun["primary"] == datetime(2026, 12, 5, 9, 0), p2_sun
    print(f"compute_phase2_windows(G3、日曜発走): primary={p2_sun['primary']}(土曜朝)")

    # 非G1・土曜施行の場合: 金曜朝09:00が主軸のはず
    sat_post_time = datetime(2026, 12, 5, 15, 40)  # 土曜日
    p2_sat = compute_phase2_windows(sat_post_time, grade="G3")
    assert p2_sat["primary"] == datetime(2026, 12, 4, 9, 0), p2_sat  # 金曜09:00
    print(f"compute_phase2_windows(G3、土曜発走): primary={p2_sat['primary']}(金曜朝)")

    # G1が土曜施行の場合でも、木曜午後が優先されるはず(等級優先のロジック確認)
    p2_g1_sat = compute_phase2_windows(sat_post_time, grade="G1")
    assert p2_g1_sat["primary"] == datetime(2026, 12, 3, 15, 0), p2_g1_sat  # 木曜(前々日)15:00
    print(f"compute_phase2_windows(G1、土曜発走): primary={p2_g1_sat['primary']}(木曜午後、等級優先)")

    p3 = compute_phase3_windows(post_time)
    assert p3["3a"] == post_time - timedelta(minutes=50)
    assert p3["3b"] == post_time - timedelta(minutes=30)
    assert p3["3c"] == post_time - timedelta(minutes=10)
    print(f"compute_phase3_windows: 3a={p3['3a']} 3b={p3['3b']} 3c={p3['3c']}")

    # due_phases: 現在時刻をずらして、該当フェーズだけが順番に出てくるか確認
    before_everything = datetime(2026, 11, 20, 0, 0)
    assert due_phases(before_everything, post_time, "G3", set()) == [], (
        "全フェーズの時刻より前なら何も返らないはず"
    )
    just_after_phase1 = p1["primary"] + timedelta(minutes=1)
    assert due_phases(just_after_phase1, post_time, "G3", set()) == ["phase1"], (
        "Phase1の時刻を過ぎた直後はphase1だけが対象のはず"
    )
    just_before_race = post_time - timedelta(minutes=5)
    all_due = due_phases(just_before_race, post_time, "G3", set())
    assert all_due == ["phase1", "phase2", "phase3a", "phase3b", "phase3c"], all_due
    print(f"due_phases(発走5分前、未実行): {all_due}（全フェーズが順序通り)")

    already_done = due_phases(just_before_race, post_time, "G3", {"phase1", "phase2", "phase3a"})
    assert already_done == ["phase3b", "phase3c"], (
        f"既に完了したフェーズは再度返らないはず: {already_done}"
    )
    print(f"due_phases(一部完了済み): {already_done}（完了済みフェーズを除外)")

    print("collection_pipeline/phase_windows.py 自己テストすべてOK")
