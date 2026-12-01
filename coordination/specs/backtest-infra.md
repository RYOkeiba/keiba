# バックテスト態勢: 棚卸しと実装範囲（2026-12-01 21:52 持ち主指示）

## 1. 棚卸し（main 時点の既存資産）

| 資産 | 役割 | 状態 |
|---|---|---|
| `ml_pipeline/time_series_split.py` | 時系列分割、`walk_forward_windows`、`assert_no_leak`、`recency_weights` | 既存。窓の月を30日近似で扱う |
| `ml_pipeline/walk_forward_runner.py` | 窓ごとの学習・予測のプール（`run_walk_forward`） | 既存。仮説ごとに特徴量を作り直す経路がある |
| `ml_pipeline/run_pdca4.py` | 窓ごとの特徴量構築を複数モデルで共有（`build_windows_once`） | 既存。部分的な共有のみ |
| `ml_pipeline/build_features.py` | 特徴量構築（対象より厳密に前の履歴だけを使う） | 既存 |
| `ml_pipeline/t001_contract.py` | 主指標（対数損失のペア差、クラスタ・ブートストラップ）、漏れ検査 | 本日 main 反映（PR #58） |
| `ml_pipeline/alpha_factory/lockbox.py` | 探索と最終検証の隔離 | 既存 |
| `ml_pipeline/alpha_factory/final_validation.py` | 最終検証の事前登録（ハッシュ）と判定 | 既存 |
| `ml_pipeline/alpha_factory/ledger.py` | 台帳の検証と追記（ROI 前提の既存スキーマ） | 既存。収集段階の仮説は登録できない（指摘済み） |
| `monitor/src/lib/ticketFormat.js` | ticket-format の精算（JS のみ） | 既存。Python 版なし |
| `coordination/specs/backtest-loop.md` (T-025) | 一巡の手順と規律 | 既存 |
| `coordination/specs/backtest-dashboard.md` | 結果のダッシュボード反映（経路の設計） | 既存（設計のみ） |
| `.github/workflows/alpha_factory.yml`, `build_alpha_data.yml`, `pipeline_watchdog.yml` | 定期実行とビルド | watchdog は PR #80 で main 収録済み（2026-12-01） |

## 2. 本日の実装（`ml_pipeline/backtest_batch.py`）

- **分割の固定**: `frozen_split_spec` が窓を一度だけ作り、仕様とハッシュ（SHA-256）を返す。全仮説がこの仕様を共有する。`verify_spec` で改変を検出する。
- **実行前の漏れ検査**: `leak_check` が、窓ごとに学習が評価開始より前であることと、評価が窓内だけであることを確かめる。`evaluate_batch` は必ずこれを先に通す。
- **特徴量の1回計算**: `build_feature_cache` が (race_id, umaban) をキーに一度だけ計算する。仮説ごとの再計算はしない。
- **複数仮説の一括評価**: `evaluate_batch` が、1回の走行で全仮説を同じ窓で評価する。対数損失の市場比較は `t001_contract.primary_comparison` を再利用する。
- **自己テスト**: 分割のハッシュ検出、市場コピーで差ゼロ、真の確率が市場に勝つ、学習への未来日付の混入を検出、の4点。

## 3. 不足として残る内容（実装せず記録）

1. **ticket-format の Python 版**: 精算（ワイド・3連複・単勝、標準配分、確定オッズ）が JS にしかない。Python で同一仕様を実装し、JS と照合するテストが必要。
2. **台帳への自動追記**: 既存の ledger スキーマは ROI 前提で、データ期間の無い収集段階の仮説を登録できない。スキーマ拡張（Muse 担当）の後に自動化する。
3. **GitHub Actions のマトリクス分割**: 仮説群を分割して並列実行するワークフロー。`.github/` の変更のため、持ち主承認と PR が要る。分数予算（backtest-infra の見積もり、定常の約870分/月に含まれる探索バッチ約600分）の実測が前提。
4. **列指向キャッシュ**: 現状は dict と JSON。データ量（G3以上 約124レース/年）では不要だが、全 JRA 対象に広げる場合は列指向（Parquet 等）を検討する。依存の追加になるため、持ち主判断。
5. **データ Release 依存**: 全範囲の実行は Release `alpha-factory-data-v1` の公開後。公開前は部分キャッシュでのみ検証できる。

## 4. 前提（既定値）
- 窓: 最初の学習 24か月、評価 3か月、ステップ 3か月（`frozen_split_spec` の既定）。窓の長さは事前登録の一部で、結果を見て変えない。
- 対象: JRA・G1〜G3（平地）。障害重賞・無等級は除外（`race_index.py` と同じ基準、生成器は PR #77）。
