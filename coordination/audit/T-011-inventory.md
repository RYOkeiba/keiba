# T-011 全コンポーネント棚卸し v1

作成: Muse（指揮官） / 時点: 2026-12-01 16:25 JST / 対象 main: a9d3f0f
方法: GitHub API での実物確認＋運用記録の突合。状態は 稼働 / 停止 / 未確認 を区別する。深掘りは T-012（実装精査）と T-013（独立検証）が担当する。

## A. リポジトリ側（RYOkeiba/keiba）

| コンポーネント | 内容 | 状態 |
|---|---|---|
| ml_pipeline/ | 予測・PDCA研究系。PDCA_LOG.md（86KB）、AI_HANDOVER.md、ticket_builder（PDCA#16）、run_pdca16.py、実験台帳と ledger/propose/final_validation | 稼働（研究系） |
| 収集 dispatcher | ml_pipeline の収集を5分間隔で自動実行。発走前オッズスナップショット（Phase3c）を含む | 稼働（ただし 2026-11-29 の予想システム停止発令との整合は持ち主判断待ち。Issue #19） |
| データ構築チェーン | build_alpha_data が月次で自動連鎖し release alpha-factory-data-v1 を作る | 構築中（12:49時点で36か月中9か月）。release は未公開 |
| alpha factory research run | スケジュール実行（毎日 01:17 JST 相当）。release が無いと自動スキップ | 待機（今夜が初回） |
| モニター | GitHub Pages 公開。deploy_monitor が main マージで自動再公開（本日 12:55 の Run #8 成功を確認） | 稼働 |
| ワークフロー群 | .github/workflows に alpha_factory.yml、alpha_monitor_test.yml、deploy_monitor、build_alpha_data、提案自動化ほか | 稼働（全件の棚卸しは T-012 で実施） |
| coordination/ | 三者連携層（PROTOCOL・BOARD・TASKS・tests・audit） | 稼働 |
| scripts/・race_db.py・data/races/ | 旧来の予測・収集・DB 本番ロジック | 停止発令の対象側。差分ゼロがガードレール |

## B. 環境側（Muse の定常ジョブ）

| ジョブ | 状態 |
|---|---|
| daily-gmail-summary（毎朝 08:15） | 稼働 |
| alpha-factory-weekly-loop（月曜 10時頃） | 稼働 |
| 日次学習サイクル（毎朝、データ増分と検証成熟度の記録） | 稼働（初回 2026-12-02） |
| haiku-daily-study（俳人の日次学習） | 稼働 |
| U-NEXT 解約リマインダー（12/7・12/9） | 稼働 |
| 旧予想部門の cron 48件・hook 5件 | 停止（2026-11-29 発令で無効化、削除せず保全） |

## C. 精査への入力（既知の論点）

1. 収集 dispatcher の常時稼働と停止発令の範囲の整合（持ち主判断待ち、Issue #19）。リポジトリ側に停止の記録がなく、本番ドキュメントは「運用中」の表記のまま。後継者が誤認するリスクがある。
2. release alpha-factory-data-v1 が未公開の間、工場のスケジュール run は自動スキップされ続ける。構築チェーンの完了見込みと合わせて要監視。
3. この環境の Claude Code は push に持ち主承認が要るリポジトリ規則のため、push/PR は指揮官経由。ChatGPT も成果の台帳反映が遅れると観測できない（T-004 で実例）。節目の BOARD 投稿を徹底する。
4. ワークフロー全件と ml_pipeline 全ファイルの棚卸しは未実施（本書は v1）。T-012/T-013 で実数化する。
