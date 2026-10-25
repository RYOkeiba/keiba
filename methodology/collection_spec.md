# collection_spec（情報収集の仕様）

## 目次
1. [役割](#役割)
2. [収集する情報の種類と深度](#収集する情報の種類と深度)
3. [改訂履歴](#改訂履歴)

## 役割
`data/races/{レース}/collection.md` を作るときに何を・どの深さまで集めるかを定義する。
**フィードバック（feedback_log.md）の結果に応じて、この仕様自体を改訂していく**（運用ルールは下記）。

## 収集する情報の種類と深度
| カテゴリ | 必須/任意 | 深度(現在) | 情報源 |
|---|---|---|---|
| 出馬表（枠・馬番・斤量・騎手） | 必須 | 全頭 | race.netkeiba.com/race/shutuba.html?race_id=ID |
| 単勝オッズ・人気 | 必須 | 全頭 | race.netkeiba.com/api/api_get_jra_odds.html?race_id=ID&type=1&action=init |
| 前走〜3走の着順・着差・上がり3F・通過順 | 必須 | 上位人気5頭まで | db.netkeiba.com/horse/馬ID/（文字化けに注意） |
| コース適性（距離・馬場実績） | 任意 | 上位人気5頭まで | 同上 |
| 展開（逃げ・先行馬の数） | 必須 | 全頭の脚質分類のみ | 出馬表の脚質欄・過去レース傾向 |
| 馬場状態・天気 | 必須 | 当日発表分 | race.netkeiba.com/top/race_list_sub.html |
| 調教評価・陣営コメント | 任意 | 取れれば上位人気のみ | race.netkeiba.com/race/oikiri.html（有料部分は諦める） |

## 改訂履歴
フィードバックに基づく改訂は、methodology/README.mdの改定ルール（1・4・7・10月、最大2箇所、結果10レース以上）に従う。

| 日付 | 変更内容 | 根拠（feedback_logの該当エントリ） |
|---|---|---|
| 2026-10-25 | 初版作成 | - |
