# feedback_log（結果との照合・フィードバック）

## 目次
1. [役割](#役割)
2. [記録フォーマット](#記録フォーマット)
3. [ログ](#ログ)
4. [collection_spec / prediction_promptへの反映状況](#collection_spec--prediction_promptへの反映状況)

## 役割
レース結果確定後、予想（prediction_prompt.mdの出力）と実際の結果を照らし合わせ、
①何が当たり/外れたか ②collection_spec.md（集める情報）への改善提案 ③prediction_prompt.md（予想ロジック）への改善提案
の3点を記録する。ここに溜まった提案が、改訂のタイミング（1・4・7・10月、結果10レース以上）で
実際にcollection_spec.md / prediction_prompt.mdに反映される。

## 記録フォーマット
```
### {レース名}（{日付}）
- 予想: ◎（勝率見込み%）○（勝率見込み%）▲（勝率見込み%）△
- 結果: 1着/2着/3着
- 的中/不的中:
- 買い目・投資額・払戻（scripts/compute_backtest_stats.pyの入力用に数値で）:
- 当たった読み:
- 外れた読み:
- collection_specへの提案（情報の種類・深度）: あれば具体的に。無ければ「なし」
- prediction_promptへの提案（判断ロジック）: あれば具体的に。無ければ「なし」
```
勝率見込み・投資額・払戻は、`scripts/compute_backtest_stats.py`（回収率・ドローダウン・
信頼区間・確率校正）と`scripts/bet_value_analysis.py`（期待値）の入力として使う。
数値の集計・採点はこれらのスクリプトが唯一の正（methodology/verification_design.md）。

## ログ
（結果確定後にここへ追記していく）

## collection_spec / prediction_promptへの反映状況
| 反映日 | 対象ファイル | 変更内容 | 根拠にしたレース数 |
|---|---|---|---|
| （まだ無し） | | | |
