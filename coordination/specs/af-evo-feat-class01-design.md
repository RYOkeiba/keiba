# AF-EVO-FEAT-CLASS-01: class_level 修正版スナップショットの設計と実装準備

作成: 2026-12-02（補佐発令の障害中作業。承認不要の準備のみ。本線の評価・台帳採否は未実施）

## 1. 欠陥の確認（実測）
- 探索側 exploration.json（9,381 レース、Lockbox 除外前）:
  - grade（重賞格付け）の充足率: 378/9,381 = 4.0%
  - class_level（新馬/未勝利/オープン）の充足率: 5,026/9,381 = 53.6%
  - 両方とも欠損: 4,355 レース（46.4%）
- 現行 build_snapshot.py は grade だけから class_level を作り、欠損を既定値 0.3 で埋めるため、
  スナップショットの大半が 0.3 になり、変異（G2-D 等）の効果が出ない（gen2 提案 §2 の指摘どおり）。

## 2. 修正方針（実装済み: ml_pipeline/evolution/class_level.py）
- 重賞は grade（G1 1.0 / G2 0.8 / G3 0.6、JG は同値）。
- 非重賞は class_level（新馬 0.2 / 未勝利 0.3 / オープン 0.7）。未知の値は欠損。
- 両方欠損は既定値を入れず欠損扱い（missing=True、value=None）。
- 市場情報（odds・popularity）は不使用。値はレース自身の属性のみ（時点リークなし）。
- build_snapshot.py に `--class-level-v2` を追加（既定の動作は不変。v2 の snapshot_id は `-classv2` 付き）。

## 3. 未決事項（補佐・参謀の判断が必要）
v2 の充足率は 53.6%（レース単位）。残る 46.4% は class_level の値が無く、モデルの入力が未定義になる。
選択肢:
- A. 評価対象を class_level が分かる 53.6% のレースに限る。gen1 との比較性が変わるため、
  比較用に gen1 も同じ部分集合で再評価する必要がある。
- B. 欠損を中立値（0.3 など）で埋め、欠損フラグを別特徴として持つ。既定値を黙って使わない点を
  台帳の仮説定義に明記する必要がある。
- 現状の v2 スナップショットは欠損を None のまま出力する。評価器に入れる前に A/B のどちらかを決める。

## 4. 次の手順（判断後）
1. 選択肢 A または B を台帳の仮説定義に反映（AF-EVO-FEAT-CLASS-01 の next_decision）。
2. 修正版スナップショットを作り、充足率を台帳に記録。
3. 変異の効果を、Train内側/Valid のみで評価（Test・Lockbox は使わない）。

## 5. 検証
- `python3 ml_pipeline/evolution/class_level.py --selftest` 通過。
- 探索側データでの内訳: grade 378 / class_level 4,648 / 欠損 4,355（coverage() の出力）。
