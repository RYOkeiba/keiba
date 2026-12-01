# T-012 実装精査（重複・無駄・計算量・古い経路）

精査実施: 2026-12-01、Claude Code（指揮官）。対象: `ml_pipeline/`配下(研究系PDCA・collection_pipeline・alpha_factory)。
方針: 実コードを読んで検証した事実のみ記録する。推測・未検証の指摘は含めない。本ファイルは指摘のみで、
本番ディレクトリ(`methodology/` `data/races/` `scripts/`)・`race_db.py`には変更を加えていない(audit only)。

## 指摘1: 統計ヘルパーの重複実装(保守リスク・分岐の恐れ)

`approx_p`(回収率差の近似p値計算)が `run_pdca12.py`・`run_pdca14.py`・`run_pdca16.py` の3ファイルにほぼ同一の
実装でコピーされている(引数名の違いのみ)。同様に `roi_excl_top_pct`(run_pdca14.py)と`roi_excluding_top`
(run_pdca19.py)は、どちらも「払戻上位pct%を除外したROI」という同一指標の独立実装であり、わずかに実装が異なる
(n_drop算出の閾値条件が違う)。

- リスク: 3〜4箇所に分散した同一ロジックは、1箇所を修正しても残りに反映されず、PDCAサイクル間で判定基準が
  静かに食い違う恐れがある。CLAUDE.md・AI_HANDOVER.mdが明記する「数値計算の正は`scripts/`のPythonコードの
  出力を正とする」という原則(ev_sharpe_simulator.py等は`scripts/compute_backtest_stats.py`を呼ぶだけ、という
  設計)が、PDCAスクリプト間のアドホックな統計ヘルパーには適用されていない。
- 現状の実害: 未確認(各ファイルは自己テストが個別に通っており、既知の結果に矛盾は見当たらない)。
- 推奨: `approx_p`・外れ値除外ROI計算を`scripts/compute_backtest_stats.py`へ集約し、各run_pdca*.pyはそれを
  呼ぶだけにする(別タスクとして起票し、既存PDCAサイクルの結果を変えないことをselftestで確認してから統合する)。

## 指摘2: `race_attributes.earlier_same_day`が本番経路から使われていない(重複・潜在的な計算量の罠)

`race_attributes.py`の`day_bias`は「対象レースより前の同日・同場・同馬場レース」を引数に取る設計で、その引数を
作る専用関数`earlier_same_day(races, race)`が定義されている。しかし実際の呼び出し元
`pdca_att.make_att_fn.bias_of`は、この関数を**呼ばず**、`day_idx`(日付・場・馬場でグループ化した辞書、
構築はO(n)一回)+`bias_cache`を使って同等の処理を独自に再実装している(性能上は正しい選択)。

- 結果、`earlier_same_day`は`race_attributes.py`自身の自己テスト以外では**呼ばれていない**(grep確認済み: 
  本番コードからの呼び出しは0件)。
- リスク: `earlier_same_day`は`races`全件を毎回線形スキャンするO(n)実装であり、将来誰かが「day_biasの入力を
  作るには`earlier_same_day`を使うのが正しい経路」と誤解して新しいスクリプトから直接呼び出すと、
  レース件数(現状約9,601件)分だけO(n²)になる(AI_HANDOVER.mdが記録する`build_features.py`の既知のO(n²)バグ
  と同じ罠が、別の場所に再発する可能性がある)。
- 推奨: `earlier_same_day`を削除するか、`make_att_fn`内の`day_idx`ベースの実装を`earlier_same_day`が
  内部で使う形に統合し、「day_biasへの入力は必ずこの経路を通す」という一本化をする(どちらも結果が変わらない
  ことをselftestで確認できる範囲の変更)。

## 指摘3: `run_pdca4.py`が`run_pdca_full.py`のロジックをコメントで参照しつつ再実装している

`run_pdca4.py`のdocstring・コメント中に「`run_pdca_full.favorite_baseline_bets`と同一ロジック」
「`run_pdca_full.build_ev_rows`と同じロジック」という記述が3箇所あるが、実際には`run_pdca_full`から
importはされておらず、`run_pdca4.py`側で独立に再実装されている。

- リスク: 「同一ロジック」とコメントで宣言しているにも関わらず、コードとしては結合されていないため、
  片方だけ修正されて実際には同一でなくなった場合に検出する仕組みが無い(自己テストはそれぞれ別々にしか
  検証していない)。
- 現状の実害: 未確認(PDCA#4〜#19は一貫してrun_pdca4.py経由の値を報告しており、run_pdca_full.py自体は
  PDCA#1〜#3の際に使われたのみで現行サイクルからは呼ばれていない)。

## 指摘4: `run_pdca_cycle.py`が孤立している(古い経路)

`run_pdca_cycle.py`は、リポジトリ全体(docs・他スクリプト・ワークフロー)のどこからも参照されていない
(grep確認: 自分自身以外からの参照0件)。ファイル冒頭のコメントによれば`data/backtest/kikuka_cache.json`
(菊花賞限定、2026-11-29の初回実行時点のデータ)を対象にした最初期の検証スクリプトであり、`run_pdca_full.py`
→`run_pdca4.py`の系譜に実質的に置き換えられている。

- 現状の実害: 無し(実行されていないので結果に影響しない)。保守対象が1ファイル分増えているだけ。
- 推奨: 削除してよいかを持ち主へ確認した上で削除する(本audit自体では削除しない。歴史的記録としての価値が
  無いことを確認したうえでの提案)。

## 精査した範囲・対象外

- `ml_pipeline/`配下の研究系(PDCA#4〜#19)・`collection_pipeline/`・`alpha_factory/`の主要モジュールを
  読んで確認した。`monitor/`(フロントエンド)は対象外(T-013の独立検証側で見る想定)。
- `collection_pipeline/fixtures/`に大きめのHTML fixture(計約580KB、3ファイル)が常にコミットされているが、
  テスト専用資産であり実行時には影響しないため、優先度低として指摘のみに留める(リポジトリサイズの観点では
  無駄だが、実装の正しさ・計算量には影響しない)。

## 合計: 重大な実害は未検出。指摘4件はいずれも「保守性・将来のリスク」であり、現行のPDCA#4〜#19の結論を
揺るがすものではない。
