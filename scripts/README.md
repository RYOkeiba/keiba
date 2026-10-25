# scripts/ 実行ツール

## 目次
1. [設計原則](#設計原則)
2. [基盤](#基盤)
3. [収集・監査・通知](#収集監査通知)
4. [検証エンジン（数値はここが唯一の正）](#検証エンジン数値はここが唯一の正)
5. [バックテスト](#バックテスト)
6. [その他](#その他)
7. [注意](#注意)

## 設計原則
確率計算・回収率・期待値の数値はPython側に固定し、Claudeは解釈のみ担当する
（methodology/verification_design.md）。構造化データの抽出はWebFetch（AI要約）ではなく
ここのスクリプト（urllib + BeautifulSoup）で行う（cycle_audit.mdの教訓）。

## 基盤
- `fetch_netkeiba.py`: netkeiba・JRA公式・gkeiba51.com等を正しいエンコーディングで
  取得する共通関数。レート制限（2秒）込み
- `race_data_audit.py`: 収集前の監査（欠損・頭数不一致・データ鮮度・出走取消・
  複数ページでの馬名不一致）。異常があれば処理を止める

## 収集・監査・通知
- `fetch_jockey_stats.py`: 騎手の通算成績取得（BeautifulSoupで列対応検証済み）
- `notify_discord.py`: Discord通知（KEIBA_DISCORD_WEBHOOK）
- `cleanup_after_race.py`: 【廃止・2026-10-25】collection.md削除方針は撤回（永続保存に変更）。
  実行は`--i-know-this-is-deprecated`無しでは拒否される
- `collect_race_info.py`: 情報収集スクリプトの骨組み（初期版、本番ロジックは
  prediction_prompt.mdの手順に統合）
- `batch_simple_cycle.py`: 【廃止】簡易版バッチ処理。対象がG3以上に絞られたため廃止

## 検証エンジン（数値はここが唯一の正）
- `probability_model.py`: オッズから市場内包確率を計算（de-vig）
- `bet_value_analysis.py`: 期待値(EV)計算。⚠️argmax選択はウィナーズカースの危険あり
  （data/backtest/kikuka_ev_lesson.md参照）
- `compute_backtest_stats.py`: 回収率・最大ドローダウン・信頼区間・確率校正の集計

## バックテスト
- `backtest_kikuka.py`: 1番人気単勝ベースライン回収率（19年分）
- `backtest_kikuka_stage2.py`: 型1ルール（前走最高着順）での再現検証
- `backtest_kikuka_fetch_cache.py`: バックテスト用データをJSONキャッシュに保存
  （再取得不要にする効率化）
- `backtest_kikuka_ev.py`: 期待値ベース選定の検証（kikuka_cache.json使用）

## その他
- `add_toc.py`: Markdownファイルの見出しから目次を自動生成

## 注意
- 秘密はコードに書かない。すべて環境変数経由（.claude/hooks/block_secrets.pyで機械的に強制）
- 馬券購入・送金系の処理はこのリポジトリに一切含めない（仮想のみのルール）
