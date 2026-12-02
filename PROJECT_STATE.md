# PROJECT_STATE（現況。上書き更新可、履歴は CHANGELOG.md）
更新: 2026-12-02（統括: Claude Code）

## 稼働状態
| 領域 | 状態 | 備考 |
|---|---|---|
| 仮想運用の予想サイクル | 稼働（クラウド単一系） | 馬券は買わない。判定日 2027-04-30 |
| 馬券戦略エンジン v1 | 実装済・公開済 | `ml_pipeline/betting/`、18戦略、仮想のみ。PR #119 |
| ダッシュボード | 公開中 | https://ryokeiba.github.io/keiba/ （戦略・運用タブ、15299f0 で公開確認済） |
| バックテスト基盤 (T-026) | 検証待ち | PR #83 head 7de98ca、第10ラウンドの独立検証待ち。採用判断への利用は検証通過まで禁止 |
| データ | Release alpha-factory-data-v1 | 10,221 R、G1-G3 平地382 R が使用可 |
| 払戻キャッシュ | 取得済 | `ml_pipeline/.cache/payouts_full.json`（gitignore） |

## 未決・ブロッカー
- ChatGPT による T-026-V10 判定待ち（ブランチ未出現）
- 未マージの監査PR: #81 #85 #99 #106 #109 #111 #113 #115 #117、基盤 #83
- Issue #78 #89 は追跡継続
- 回帰CI(.github/workflows/regression.yml)はローカルブランチ cc-ci の 04ab3da9319a2bc2acd69dc12bc6c874fb559ff8 に作成済み。push は push_guard が遮断。持ち主の SHA 承認待ち（自己承認しない）
- 組合せの発走前オッズ・確定オッズ取得時刻の裏付けが無い（EV は推定）

## 実績と仮想の区別
実際の馬券購入: なし。すべて仮想。バックテスト値は探索結果で、収益性の保証ではない。
