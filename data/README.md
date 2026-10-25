# data/ 情報収集ステージング

## 目次
1. [構成](#構成)
2. [ライフサイクル](#ライフサイクル)
3. [運用ルール](#運用ルール)

レースごとに収集した生情報を一時的に貼る場所。

## 構成
```
data/races/YYYY-MM-DD_レース名/
  ├── collection.md  収集ファイル（methodology/collection_spec.mdの仕様で収集。レース終了後に自動削除）
  └── prediction.md  予想結果（methodology/prediction_prompt.mdで生成。根拠つき。削除しない）
```
結果と反省は `methodology/feedback_log.md` に集約し、個別レースディレクトリには残さない。

## ライフサイクル
1. collection_spec.mdの仕様に沿って `collection.md` を作成
2. prediction_prompt.mdを使って `collection.md` → `prediction.md` を生成
3. レース結果確定後、`methodology/feedback_log.md` に的中/外れ・改善提案を追記
4. `scripts/cleanup_after_race.py <レースディレクトリ名>` で `collection.md` を削除
   （feedback_log.mdに該当レースのエントリが無いと削除をブロックする安全装置あり）
5. feedback_log.mdに溜まった提案は、改訂のタイミング（1・4・7・10月、結果10レース以上）で
   collection_spec.md / prediction_prompt.md に反映する

## 運用ルール
- netkeibaへのアクセスは2秒以上間隔をあける（handover/ALL.md §4）
- 秘密情報（API keyなど）はここに書かない
- 数値は数値のまま記載し、帳簿（Googleシート）への転記時に加工しない
