# 世代評価の公開用サマリー v1

`monitor/public/evolution_history.json` の同一オリジン静的配信が任意の読み取り境界です。本PRはファイルを生成・公開せず、弐号機の非公開データや認証情報にも接続しません。未配信、空、形式不正、評価保留は区別して表示します。PDCA記録と過去の探索台帳は、この評価系列に転用しません。

発行側は、公開可能な集計値だけを出してください。個別レース行、特徴量、認証情報、内部ログ、自由記述は含めません。集計前に発走前の入力とスコアの固定、未使用の同じレース集合と出走馬集合、公式結果、政策登録時刻、所在・監査IDを別途検証します。UIが確認する形式は証跡自体の監査を代替しません。未検証の履歴や合成値は公開しません。

- ルート: `{ "schema": 1, "production_promotion": false, "records": [] }`。UTF-8、256 KiB以下、最大250件。各 `(stream_id, policy_id, generation, candidate_id)` は一意。
- 識別: `stream_id` は `LOCAL` または `JRA`、`policy_id` は `unit02-market-paired-v1`。世代は非負整数。候補IDは英数字で始まる64字以下の英数字・ドット・アンダースコア・ハイフン。 `run_id` は `<Actions run ID>.<attempt>`、`source_commit` はコミットの小文字16進40桁、`evaluated_at` はUTCのISO時刻。
- 判定: `status` は `held`、`candidate`、`rejected`。対応する `reason` はそれぞれ `no_registered_prestart_feature_snapshot` または `fewer_than_101_unused_races`、`mean_and_ci_below_market`、`market_or_uncertainty_gate_failed`。件数は `n_races` の非負整数。 `candidate` は研究内の記録であり、本番昇格ではありません。
- 同一サンプルでの指標: `candidate_log_loss`、`market_log_loss`、`mean_paired_difference`（候補−市場）、`confidence_interval_95`（差の95%区間 [下限, 上限]）。保留時はすべて `null`。採点済みの行は事前固定窓の101件以上が必要で、未丸めの値を発行します。
- 紙上精算: `paper_stake_yen`、`paper_payout_yen` は算出可能な確定済み仮想精算の円整数。根拠がない場合は両方 `null`。表示側は正の投資額に対し払戻÷投資×100を表示し、投資なしは未確定表示とします。無関係な収支からの補完はしません。
- 本番昇格と実投票には接続しません。T-026は別ゲートで保留。回収率100%超は長期目標で、稼働・完成・採否の条件ではありません。

検証: `cd monitor && npm ci && node scripts/evolution_history_selftest.mjs && npm run build`
