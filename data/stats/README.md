# data/stats/ 統計データの蓄積

## 目次
1. [役割](#役割)
2. [構成](#構成)
3. [運用方針](#運用方針)

## 役割
methodology/collection_spec.md の「AI・統計的優位性データ」を、毎回ゼロから集計せず
**蓄積・再利用**するための置き場。collection.mdが「そのレース1回限りの使い捨て」なのに対し、
ここは永続（削除対象外）。

## 構成
```
data/stats/
  odds_history/      オッズの時系列スナップショット（資金の動きを検出）
  jockey_trainer/     騎手・調教師の条件別成績（未整備、段階的に構築）
  pedigree/           血統統計（未整備）
  course_bias/        枠番・コース別統計（未整備）
  speed_index/        スピード指数（未整備）
  bets_ledger.jsonl    実レース（テスト除く）のAI買い目・投資額・払戻を1行1件で記録
  favorite_ledger.jsonl 同じレースで1番人気単勝を同額購入した場合の結果（ベースライン比較用）
  monthly/             scripts/monthly_review.pyが出力する月次振り返り（YYYY-MM.md）と
                       累計振り返り（cumulative.md、判定日2027-04-30の判断に使う）
  weekly/              scripts/weekly_collection_report.pyが出力する週末収集状況（YYYY-MM-DD.md）
```

### bets_ledger.jsonl / favorite_ledger.jsonl の記録ルール
`methodology/feedback_log.md`に実レースの結果を記録する際、**同じタイミングで**
両ファイルに1行ずつ追記する（テスト手順レースは記録しない。詳細は
methodology/verification_design.md・feedback_log.mdの記録フォーマット参照）。

bets_ledger.jsonl（AI、1買い目=1行）:
```json
{"race_id": "...", "race_name": "菊花賞", "date": "2026-10-25", "stake": 2000, "payout": 0, "predicted_prob": null, "methodology_version": "collection_spec@b1e73b8, prediction_prompt@432164d"}
```
favorite_ledger.jsonl（1番人気単勝、1レース=1行、AIが見送っても必ず記録）:
```json
{"race_id": "...", "race_name": "菊花賞", "date": "2026-10-25", "stake": 5000, "payout": 0, "favorite_umaban": "8", "favorite_odds": 1.7}
```
**「見送り」判断でも`stake: 0, payout: 0`でbets_ledger.jsonlに記録する**（選択バイアス防止）。
feedback_log.mdの自由記述からの事後的な正規表現パースはしない（抜け・誤読のリスクが
あるため）。記録時に直接ここへ書く運用とし、scripts/monthly_review.pyはこの2ファイルを
唯一の入力として集計・ベースライン比較する。methodology_versionは
`python3 scripts/methodology_version.py`の出力をそのまま使う。

## 運用方針
- 各レースの収集時（collection.md作成時）に、該当カテゴリのスナップショットをここに追記する
- 一度集計した統計（例: ある騎手の京都芝2000-3000mでの成績）は、次回以降同じ条件のレースで
  再利用する。毎回取り直さない（netkeiba負荷軽減、2秒以上間隔ルールの遵守にもつながる）
- 空のカテゴリ（jockey_trainer/pedigree/course_bias/speed_index）は、データ源の確保ができ次第
  段階的に埋めていく。cycle_audit.mdで「任意→必須」への格上げを判定する
