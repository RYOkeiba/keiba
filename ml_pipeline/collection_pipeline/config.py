#!/usr/bin/env python3
"""collection-pipeline config: 段階的事前収集パイプラインの定数・対象切替設定。

設計方針(持ち主承認の設計案v2、2026-11-29):
- 既存本番系(data/races/・methodology/prediction_prompt.md)とは完全隔離・ドライラン前提。
  このパイプラインの出力を本番の仮想投資判断に使う変更は別途・個別に持ち主へ報告する。
- 対象レースはデフォルトG1〜G3(JRA平地重賞、CLAUDE.mdの本番対象と同一基準)だが、
  全レース対象への切替を環境変数 ML_PIPELINE_TARGET_MODE="ALL" で可能にする
  (持ち主依頼「config.pyで全レース対象にも切替可能な設計」に対応)。
- Phase2(枠順・条件確定)のタイミングは、持ち主からの実態修正指示を反映:
  「JRAの枠順確定はG1は木曜午後、その他は土曜レースが金曜朝・日曜レースは土曜朝」。
  火曜固定という当初案は誤りだったため撤回し、以下の値に修正した。
"""
from __future__ import annotations

import os

# ── 対象レースの切替 ──────────────────────────────────────────────
from datetime import datetime, timedelta, timezone

_JST = timezone(timedelta(hours=9))  # JSTは夏時間なし。zoneinfo/tzdata非依存で固定オフセットを使う


def now_jst() -> datetime:
    """現在時刻をJST(日本時間)のnaive datetimeで返す。
    発走時刻(post_time)はnetkeiba由来のJST naive値なので、比較する「現在時刻」も必ずJSTに揃える
    (GitHub ActionsのrunnerはUTC。datetime.now()を使うと9時間ずれ、発走済みレースを
    未来と誤認する/fetched_at<post_time監査が9時間分緩むリークを招く、2026-11-30監査で指摘)。"""
    return datetime.now(_JST).replace(tzinfo=None)


TARGET_MODE_ENV_VAR = "ML_PIPELINE_TARGET_MODE"
DEFAULT_TARGET_MODE = "G1_G3"
VALID_TARGET_MODES = ("G1_G3", "ALL")
TARGET_GRADES = {"G1", "G2", "G3"}  # J.G1-3(障害重賞)は平地重賞ではないため含めない


def get_target_mode() -> str:
    """環境変数ML_PIPELINE_TARGET_MODEで切り替える。未設定時はG1_G3(本番と同一基準)。"""
    mode = os.environ.get(TARGET_MODE_ENV_VAR, DEFAULT_TARGET_MODE)
    if mode not in VALID_TARGET_MODES:
        raise ValueError(f"{TARGET_MODE_ENV_VAR}は{VALID_TARGET_MODES}のいずれかであること: {mode!r}")
    return mode


def is_target_race(grade: str | None, mode: str | None = None) -> bool:
    """このパイプラインの収集対象レースかどうかを判定する。
    mode省略時はget_target_mode()(環境変数)に従う。
    """
    mode = mode if mode is not None else get_target_mode()
    if mode == "ALL":
        return True
    if mode == "G1_G3":
        return grade in TARGET_GRADES
    raise ValueError(f"未知のtarget_mode: {mode}")


# ── netkeibaアクセス制御(既存scripts/fetch_netkeiba.pyの値を継承、新規制定しない) ──
RATE_LIMIT_SEC = 2.0
TIMEOUT_SEC = 20
MAX_RETRIES = 3
BACKOFF_BASE_SEC = 2.0  # 2秒→4秒→8秒(標準的な2倍バックオフ)

# ── Phase1: 事前ベース収集(静的データ) ──────────────────────────────
# 根拠: JRAの出走登録・重賞スケジュールは通常1週間以上前に確定済み。
# 過去走・血統・通算成績は枠順確定前でも安定データなので最も早く安全に取れる。
PHASE1_LEAD_DAYS = 4          # 発走4日前
PHASE1_HOUR = 9               # 09:00(低トラフィック時間帯)
PHASE1_CATCHUP_LEAD_DAYS = 2  # 未実行時のキャッチアップ(発走2日前)

# ── Phase2: 枠順・条件確定収集(準静的データ) ─────────────────────────
# 根拠(2026-11-29、持ち主の実態修正指示を反映):
# - G1は木曜午後に枠順抽選・確定することが多い
# - 土曜施行レースは金曜朝、日曜施行レースは土曜朝に出馬表が確定することが多い
# - いずれの場合も、前日18:00の「保証実行」で取消・騎手変更の後追い検知を兼ねる
PHASE2_G1_WEEKDAY = 3          # 木曜(月曜=0)
PHASE2_G1_HOUR = 15
PHASE2_SAT_RACE_WEEKDAY = 4    # 金曜(土曜施行レース向け)
PHASE2_SAT_RACE_HOUR = 9
PHASE2_SUN_RACE_WEEKDAY = 5    # 土曜(日曜施行レース向け)
PHASE2_SUN_RACE_HOUR = 9
PHASE2_GUARANTEED_LEAD_DAYS = 1  # 前日(保証実行、全レース共通)
PHASE2_GUARANTEED_HOUR = 18

# ── Phase3: 直前スナップショット収集(直前オッズ・馬体重・取消/変更) ───────
# 根拠: methodology/collection_spec.mdの既存運用上の確定点
# (発走45分前=収集開始締切、発走10分前=値の後付け禁止)と整合させる。
PHASE3A_MINUTES_BEFORE = 50   # 本試行(既存45分前締切より5分早く開始、安全マージン)
PHASE3B_MINUTES_BEFORE = 30   # リトライ(10分前ラインまで余裕を残す)
PHASE3C_MINUTES_BEFORE = 10   # 直前オッズのみ軽量更新(既存の確定ラインと一致)

# ── 安全スキップ閾値 ──────────────────────────────────────────────
SAFETY_SKIP_MAX_MISSING_WEIGHT_RATIO = 0.2  # 馬体重欠損が出走馬の20%超ならスキップ

# オッズ欠損率の上限(2026-11-30修正、最終レビューで発覚): 当初は「1頭でもオッズ欠損が
# あればスキップ」(SAFETY_SKIP_REQUIRE_ALL_ODDS=True)としていたが、取消・除外馬が
# 1頭いるだけで出走馬全体が安全スキップされてしまう(取消は重賞でも普通に起きるため
# 実運用上の影響が大きい)。馬体重欠損と同じ「比率の上限」方式に統一し、取消1頭程度は
# 許容しつつ、オッズが大部分非公開(=未発表状態そのもの)の場合は確実にスキップする。
SAFETY_SKIP_MAX_MISSING_ODDS_RATIO = 0.2


if __name__ == "__main__":
    import os as _os

    # 自己テスト: 環境変数での対象切替・grade判定
    assert get_target_mode() == "G1_G3", "環境変数未設定時はG1_G3がデフォルトのはず"
    assert is_target_race("G1") is True
    assert is_target_race("G2") is True
    assert is_target_race(None) is False, "等級不明(未重賞)はG1_G3モードでは対象外のはず"
    assert is_target_race("JG1") is False, "障害重賞は平地重賞ではないので対象外のはず"
    print("is_target_race(G1_G3モード): G1/G2/G3のみ対象、障害重賞・未重賞は対象外を確認")

    assert is_target_race(None, mode="ALL") is True, "ALLモードなら等級不明でも対象のはず"
    assert is_target_race("JG1", mode="ALL") is True
    print("is_target_race(ALLモード): 等級に関わらず全レースが対象になることを確認")

    _os.environ[TARGET_MODE_ENV_VAR] = "ALL"
    try:
        assert get_target_mode() == "ALL", "環境変数ALLが反映されるはず"
        assert is_target_race(None) is True, "環境変数経由でもALLモードが効くはず"
    finally:
        del _os.environ[TARGET_MODE_ENV_VAR]
    print("get_target_mode: 環境変数ML_PIPELINE_TARGET_MODEによる切替を確認")

    _os.environ[TARGET_MODE_ENV_VAR] = "invalid_mode"
    try:
        get_target_mode()
        raise RuntimeError("不正なmode値でエラーにならなかった(自己テスト失敗)")
    except ValueError:
        print("get_target_mode: 不正な環境変数値を正しく拒否することを確認")
    finally:
        del _os.environ[TARGET_MODE_ENV_VAR]

    # Phase2タイミングの整合性チェック(持ち主指示の反映確認)
    assert PHASE2_G1_WEEKDAY == 3 and PHASE2_G1_HOUR == 15, "G1は木曜午後のはず"
    assert PHASE2_SAT_RACE_WEEKDAY == 4, "土曜施行レースは金曜のはず"
    assert PHASE2_SUN_RACE_WEEKDAY == 5, "日曜施行レースは土曜のはず"
    print("Phase2タイミング定数: G1=木曜午後、土曜施行=金曜、日曜施行=土曜 を確認")

    print("collection_pipeline/config.py 自己テストすべてOK")
