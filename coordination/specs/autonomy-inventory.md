# 運用工程の棚卸し（無人実行の現状。2026-12-02）
範囲: 予想生成→発走前ロック→確定払戻での精算→モニター更新→台帳記録・学習サイクル。
凡例: [A] GitHub Actions で無人実行（起動条件を確認済み）／[B] 機械的だが手動起動（workflow_dispatch のみ）／[C] AI（LLM）や人の作業に依存／[?] 存在は確認、動作は未検証。

| 工程 | 現状 | 根拠 |
|---|---|---|
| 収集ディスパッチ（レース収集の状態機械） | [A?] 5分おき cron。動作は未検証 | ml_pipeline_collection.yml（schedule）。export の step に predicting / bet_lock が定義されている |
| 死活・異常の監視 | [A] 3時間おき cron | pipeline_watchdog.yml（cron "17 */3 * * *"） |
| 日次の alpha 研究（検証・台帳） | [A] 毎日 01:17 JST | alpha_factory.yml（cron '17 16 * * *'）。直近の schedule run は未確認（12/2 は一覧に無い） |
| モニターの公開（Pages） | [A] main 更新・収集完了・研究完了の後に自動デプロイ | deploy_monitor.yml（push / workflow_run、15分スロットル） |
| 回帰テスト・合成テスト | [A] PR と main push で自動 | regression.yml、alpha_monitor_test.yml（PR のみ） |
| 過去データの構築（build_alpha_data） | [B] 手動起動のみ | build_alpha_data.yml（workflow_dispatch / pull_request） |
| 予想の印（◎○▲★△）の生成 | **[C] LLM が prediction.md を書く、または人が決める** | methodology/prediction_prompt.md、data/races/。コードによる決定的な印生成は無い（plan_builder は印を入力とする） |
| 発走前の買い目ロック | [C] 印が決まってから、手動またはセッション型AIが実行。案Fの生成関数（plan_builder.build_plan_ladder、オッズ不要）は存在 | ticketFormat.js / plan_builder.py。ロックファイル（provisional-*.json）はリポジトリに無い |
| 出馬表・前日オッズの取得 | [C?] 収集ディスパッチに含まれるか未確認。手動取得の記録あり | Muse の手作業転記（払戻データ）、fetch_netkeiba.py |
| 確定払戻の取得 | [B] payouts_full.py は手動実行（引数なしで取得が走る） | ml_pipeline/betting/payouts_full.py |
| 精算（ロック済み買い目 × 確定払戻） | [A?] モニターの settleHistory で表示時に計算。バッチとしての精算ジョブは無い | ticketFormat.js |
| 台帳記録（alpha 台帳へ取り込み） | [B] ledger_sync は手動またはセッション型AI | alpha_factory/ledger_sync.py（selftest あり） |
| 学習サイクル（仮説→評価→採否） | [C] 仮説生成（Gemini／ChatGPT）、監査（ChatGPT）、採否は持ち主判断 | coordination/PROTOCOL.md、candidates.md |
| 承認（push_guard の SHA 承認、本番採用） | [C] 持ち主の判断 | .claude/hooks/push_guard.py、DECISIONS.md |
| 失敗時の通知 | [C] 一部は Issue 起票、通知はセッション経由 | autonomous_issue_agent.yml、watchdog |

## 結論（事実）
- **無人で回っているのは、収集の定期実行、監視、日次の研究、モニターの公開、テスト**。
- **無人化されていないのは、予想の印の生成、ロックの実行、払戻の取得と台帳取り込み、仮説の生成・監査・採否**。
- 特に「印の生成」は、コードで決定的に行えていない。ここが自律化の最大の不足。
