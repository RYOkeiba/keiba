# シャドー特徴量アブレーション: 対応差と網羅性（未接続）

内部の記述集計に限定する。集計値を見て後から特徴・距離帯・閾値を選ばない。入力に存在しない採用基準を仮置きせず、`recommendation:null` と `decision_status:"admission_and_inference_not_registered"` を常に明記する。合成結果は実績や公開モニターに流さない。定期実行、運用経路、Lockbox、実購入、本番ポインタは変更しない。T-026 HOLDは不変。

## 収集するもの

同一出走集合・公式勝者・発走前スナップショットについて、同一モデルの全特徴と対象特徴を除いた版を対応させる。比較の符号は **除去版−全特徴版** の勝者対数損失。正ならその窓では特徴を入れた方が低損失、負なら逆。これは記述値で、採否や因果関係は示さない。

- 各レース: `scored/unscored`、不足理由、会場・距離帯・馬場、対応差（採点不可はnull）。想定レースの一覧は上流で確定し、不足行を除外しない。
- 各会場・距離帯・馬場: 予定、採点、不足件数、全特徴／除去版の対数損失、平均対応差。指定閾値との関係は網羅性の目印だけ。宣言されているが0件の区分と、宣言外に該当した区分を分ける。区分は各軸の周辺集計で、同時に複数軸へ同じレースが入る。軸を跨いだ合計は作らない。
- 出力は個別レースIDを含む内部用。公開へ渡す場合は別途集計と匿名・秘匿情報の検証を通す。このCLIを直接公開用にしない。

## CLIと入力（v1）

```
python3 ml_pipeline/evolution/shadow_ablation.py \
  --envelope "$RUNNER_TEMP/verified-ablation-window.json" \
  --expected-sha256 "$INDEPENDENTLY_PINNED_ENVELOPE_SHA256"
```

`schema:1`、`policy`、`rows[]`。エンベロープの出所と期待ハッシュは、生成元とは別のGitHub上の検証境界で確定する。テストの閾値は合成専用。実データへの既定値はない。

- `policy`: `policy_id`, `stream_id`（LOCALまたはJRAのどちらか）、`model_id`, `feature_id`, `protocol_id`（候補ペアの作り方を固定した登録ID）、`registration_commit`, `registered_at`, `end_at`, `dimensions`。軸は `venue`, `distance`, `condition`。各軸は `minimum_scored`（事前決定した正の整数）と `cohorts`（会場・馬場はコード列、距離は重なりのない `{id,minimum_m,maximum_m}`）。
- `rows[]`: 一意の `race_id`、`stream_id`、`post_time`、`venue_code`、`distance_m`、`condition_code`。未採点の理由が既知なら `upstream_gap`（正式結果なし、事前特徴なし等の有限コード）を付録として記録する。
- 採点行: `locked_at`, `lock_commit`, `result_at`, `official_result_commit`, `feature_manifest_sha256`, `full_input_sha256`, `ablated_input_sha256`, `forecast_sha256`, `full_scores`, `without_feature_scores`, `winner`。全特徴と除去版の確率はそれぞれ同一の馬IDに対する正規化済み分布。予想ハッシュの規約は `immutable_digest` のとおり。各SHA・時刻・除去以外を一定にしたこと・確定結果の公式性は上流で照合する。このCLIの構文検査を証跡の代わりとしない。

### 本稼働前に未決

独立単位、時系列交差検証／未使用窓への振り分け、多重比較の扱い、採用と除外の実務的効果閾値、最小件数の実値、欠損時に採否を保留する条件は事前登録が必要。これらは一般の進化判定やT-026の既存条件から転用しない。独立確認があるまで記述結果のままにする。採否後のシャドー選択やロールバック接続も本差分外。

テスト: `python3 -m unittest discover -s ml_pipeline/evolution -p 'test_shadow_ablation.py' -v`。
