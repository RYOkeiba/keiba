# cycle_overview（自動サイクル全体図）

## 目次
1. [全体の流れ](#全体の流れ)
2. [関連ファイル](#関連ファイル)
3. [有効性の自律判別について](#有効性の自律判別について)

## 全体の流れ
```
① 情報収集    collection_spec.md の仕様に沿って data/races/{レース}/collection.md を作成
② 予想        prediction_prompt.md で collection.md → prediction.md を生成、Discord通知
③ 結果収集    レース確定後、結果を取得
④ フィードバック  feedback_log.md に 予想 vs 結果、改善提案（収集/予想ロジック双方）を記録
⑤ 自動判別    cycle_audit.md の基準で、収集カテゴリ・判断の型・予約タスクの有効/無駄を継続判定
⑥ （廃止）        collection.mdの削除は2026-10-25に撤回（再現性確保のため永続保存に変更、
               持ち主確認済み。scripts/cleanup_after_race.pyは廃止、詳細はcycle_audit.md参照）
⑦ 改訂        1・4・7・10月、結果10レース以上そろったタイミングで
              collection_spec.md / prediction_prompt.md に反映（最大2箇所、持ち主へ報告）
```
実質のステップは①〜⑤と⑦（⑥は廃止済みの旧ステップ）であり、①〜⑤は競馬主軸（私）の
自律実行の範囲内。⑦のうち予約タスク(cron)の変更は持ち主確認必須。
（2026-11-09修正、RO-1: 総括を実態に合わせた）

## 関連ファイル
- methodology/README.md … 手法のバージョン管理・改訂ルール
- methodology/v1_2026-10.md … 判定基準（固定・変更不可）
- methodology/verification_design.md … 予想検証の設計（リーク防止・最終判定の3区分）
- methodology/collection_spec.md … 何を集めるか
- methodology/prediction_prompt.md … どう予想するか
- methodology/feedback_log.md … 結果との照合・改善提案
- methodology/cycle_audit.md … 有効/無駄の自動判別
- methodology/operational_practices.md … Plan Mode・並列Subagentの使い方
- methodology/troubleshooting_faq.md … よくある詰まり所のFAQ
- data/races/{レース}/collection.md（永続）, prediction.md（永続）
（collection.mdは2026-10-25に「一時」から永続保存へ変更済み。2026-11-09表記修正、RO-1）
- scripts/notify_discord.py ／ scripts/cleanup_after_race.py（廃止。collection.mdの
永続保存に伴い使わない。2026-11-09注記追加、RO-1）

## 有効性の自律判別について
サイクルの各要素（情報の種類、判断ロジック、予約タスクの頻度）は、
cycle_audit.mdの基準で継続的に自動評価される。無駄と判定されたものは
「削除・変更の提案」としてログに残るのみで、実際の変更は既存の承認ゲート
（手法変更＝1/4/7/10月・結果10レース以上、予約タスク変更＝持ち主確認）を必ず通す。
これにより「自律的に改善し続ける」ことと「暴走しない」ことを両立する。
