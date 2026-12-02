# ROADMAP（Phase 0–13）
状態: ✅完了 / 🔶進行 / ⬜未着手

| Ph | 内容 | 状態 | 成果物 |
|---|---|---|---|
| 0 | 現状調査・退避 | ✅ | PROJECT_STATE.md |
| 1 | 構成・技術的負債整理 | 🔶 | TASKS.md、T-010 |
| 2 | データ品質 | 🔶 | T-026 ほか、Release データ |
| 3 | AI予想エンジン | 🔶 | betting/strategies.py（市場印の代理） |
| 4 | 勝率・順位確率の較正 | ✅ | betting/probability.py |
| 5 | 馬券戦略エンジン | ✅ | betting/{tickets,allocation,strategies}.py |
| 6 | EV・可変配分・リスク | ✅ | allocation.py、見送り許容変種 |
| 7 | バックテスト・比較 | ✅ | betting/backtest.py、results/ |
| 8 | 精算・PDCA | 🔶 | PDCA.md、T-001-5 |
| 9 | ダッシュボード統合 | 🔶 | monitor/（戦略タブ済、運用状況タブ追加） |
| 10 | 自動化・CI/CD | 🔶 | deploy_monitor.yml 稼働、回帰CIは SHA 承認待ち |
| 11 | 結合テスト・セキュリティ・性能 | ⬜ | TEST_REPORT.md |
| 12 | 本番公開・最終監査 | ⬜ | |
| 13 | 継続的自己改善基盤 | 🔶 | T-020/T-024/T-025 |
