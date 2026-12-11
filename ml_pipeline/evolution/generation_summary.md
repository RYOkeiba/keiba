# 弐号機: 公開用シャドー世代サマリー

このCLIは集計専用。ネットワーク、台帳更新、公開、昇格、投票を行わない。生成元と確認者が証跡を検証して固定したエンベロープがなければ本番用の評価数値を作らない。空の場合の標準出力は `{"production_promotion":false,"records":[],"schema":1}`。不正な入力の場合は標準出力なし・非ゼロで終了する。入力の原文と個別行はログ・公開成果物に含めない。

```
python3 ml_pipeline/evolution/generation_summary.py \
  --envelope "$RUNNER_TEMP/verified-window.json" \
  --expected-sha256 "$INDEPENDENTLY_PINNED_ENVELOPE_SHA256"
```

ハッシュは権限のある読み取り検証ステップから渡す。CLIの直前に未検証ファイルのハッシュを計算して渡すことは証跡にならない。外部サイトを呼ばず、既存のGitHub Actions・コミット・公式結果監査の境界で入力を構築する。GitHubサーバー時刻・SHA、結果の公式性、特徴量が発走前に固定した入力であること、候補が公式結果に触れずに点数を固定したこと、`eligible_inventory` の完全性、同一市場と出走集合、市場確率の作り方は上流の検証者が実データに対し照合する。このCLIはその代替ではない。run_id / commit はGitHub証跡の参照先であり、構文チェックだけで信頼は得られない。ワークフローへの接続と上流の独立検証は別作業。

## 証跡エンベロープ v1

- ルート: `schema:1`, `policy_id:"unit02-market-paired-v1"`, `policy_sha256`（弐号機の固定 `policy-v1.json` のUTF-8のバイト列）、`registration_commit`, `registration_recorded_at`, `windows[]`。決定済み履歴を含め、同一ストリームの窓は時刻順。出し直しで過去の採否を変えず、旧窓のIDを省いて既使用レースを再採点しない。レジストリの追記・保持は上流の責務。
- 窓: `stream_id`, `generation`, `candidate_id`, `candidate_registration_commit`, `candidate_registration_recorded_at`（固定した候補のGitHub証跡）、`run_id`（Actions ID.attempt）、`source_commit`, `evaluated_at`, `eligible_inventory[]`, `selected[]`。`eligible_inventory` は利用可能な全レースの `{race_id, post_time}`（発走順、同時はID順）。採点候補は未使用の先頭101件＋最後と同時刻の全件。窓が開いている間の保留に対しては前回採点した扱いとしない。
- レース: `race_id`, `post_time`, `snapshot_recorded_at`, `snapshot_commit`, `prestart_features_sha256`, `result_recorded_at`, `result_commit`, `forecast_sha256`, `market` と `candidate`（同一出走馬ID→確率）、`winner`（出走馬ID）。予想ハッシュは `policy_id, stream_id, generation, candidate_id, race_id, post_time, market, candidate, prestart_features_sha256` をキー順に整列したコンパクトUTF-8 JSON（`canonical` と同じ規約）のSHA-256。時刻はUTC。
- 紙上精算: `paper` は省略可。使う場合は `stake_yen, payout_yen, result_commit, settlement_commit, forecast_sha256`。採点窓内の全件に根拠がある場合だけ合計を出す。一部欠ける場合は両方 `null`。無関係な紙上収支の合算や、回収率を採否条件にすることは禁止。

公開側の形式はモニターの世代サマリーv1。101件未満は対数損失・CIが `null`。101件以上の棄却窓も候補／市場の両対数損失を出す。ペア差の95%区間には凍結済みの1.984を使う。研究候補と本番は別で、`production_promotion:false`。T-026 HOLDは不変。

検証: `python3 -m unittest discover -s ml_pipeline/evolution -p test_generation_summary.py -v`

## 6段階仕様への接続点

個別の非公開証跡には各レースの **取得済み／スコア固定／公式確定／欠損** を状態とRUN IDで記録する。スコア未固定・払戻未確認の件数は運用監視へ送り、採点済みとしては発行しない。ここから出る公開行は、採点済み窓の候補と市場の対数損失、または保留状態だけ。

特徴量の除去比較は、同じ発走前スナップショットから固定済み候補と除去版を作り、セグメントごとの対象件数・欠損件数・同一レース集合を非公開で保存する。検証窓を見てから比較候補やセグメントを変えない。採否用の未使用窓を再利用せず、探索と確認を別にする。現時点の公開形式はセグメント別計測を含まず、この段階は未接続。

シャドー候補の系譜には親候補ID・登録・評価窓・証跡SHAを残す。事前固定した自動ロールバック条件を満たしたら、シャドーの選択ポインタだけを最後に確認済みの候補へ戻す。既存の履歴行を消さず、理由・時刻・切替前後のSHAを追記する。本番ポインタはこのジョブから更新しない。自動ロールバックと各段階の履歴生成はこのPRでは実装しない。
