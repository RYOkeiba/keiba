# TASKS（三者連携タスク台帳）

規則は coordination/PROTOCOL.md。状態: open / claimed / in_review / done / blocked。行の編集は指揮官と当該担当のみ。

| ID | タスク | 担当 | 状態 | 備考 |
|---|---|---|---|---|
| T-001 | 【epic】完全独立した競馬予測システムの構築 | 未定 | open | 指揮官が分解して子タスクを発行する |
| T-002 | 【epic】モニター用 育成ゲーム風アプリの発展 | Claude Code | claimed | 既存モニターが土台。T-001 と同一データ層で完全同期。モニターは表示専用。子タスクT-002-1〜2参照 |
| T-002-1 | 5頭＋印(◎○▲★△)＋理論の表示対応 | Claude Code | in_review | RaceCard.jsxの印序列を新仕様に修正(5頭まで表示)、RaceDetailSheetに理論(タグ・根拠・反証条件)表示と「印未確定」の明示を追加。表示層のみ、予測側ロジック無変更。`npm run build`成功を確認済み |
| T-002-2 | 過去4レース(JC・マイルCS・東京スポーツ杯・エリザベス女王杯)の履歴追加 | Claude Code | in_review | `monitor/public/historical_supplement.json`(data/races/の外)に出典明記で格納、`useDashboardData.js`でrace_id重複を避けて合算表示。data/races/・race_db.py・export_monitor_data.pyは無変更 |
| T-003 | PDCA#16 評価スクリプト run_pdca16.py の作成・自己テスト・PR化 | Claude Code | done | PR #23 で main 反映済み（ml_pipeline/run_pdca16.py +292、1ファイルのみ、本番ロジック差分0を指揮官が検証）。本実行は対象外 |
| T-004 | 精査レポート Issue #19 へのスナップショット結果 追記文の作成と投稿 | ChatGPT WORK | done | 文案は ChatGPT がブランチ cc-issue19-snapshot-note / 780e531 で作成（handover/issue-19-alpha-data-snapshot.md）。投稿は指揮官が実施（Issue #19 コメント 7303685979） |
| T-005 | 三者連携レイヤー（coordination/）の設置 | Muse | done | PR #25 で main 反映済み |
| T-900 | 【システムテスト】連携一往復の確認 | Claude Code | done | 合格。記録は coordination/tests/T-900.md（cc のローカルコミット 0e02fc0 の内容を指揮官が PR 化）。詳細は BOARD の結果記録 |
| T-010 | 【epic】全システム・全アプリ精査と最効率化 | Muse（統合） | claimed | 棚卸し→精査→統合レポート→改善タスク化。各核は配下サブエージェント併用 |
| T-011 | 全コンポーネント棚卸し（リポジトリ＋定常ジョブ） | Muse | done | coordination/audit/T-011-inventory.md（v1） |
| T-012 | 実装精査（重複・無駄・計算量・古い経路） | Claude Code | in_review | 2026-12-01訂正: 従前の記載（`cc-t012-audit`/`2a52fea`）はブランチ・コミットとも実在せず、指摘内容も未作成だった（phantom記録、BOARD参照）。指揮官が実際に精査し直し、指摘4件を`coordination/audit/T-012-findings.md`へ記録（`cc-t012-audit`実ブランチ、PR #39でmain反映済み）。claim重複の`cc-t012-claim`は複数の既存ファイルを削除する古いmain基準のブランチであり不採用・マージしない。検証はcxまたはMuseが実施してからdoneにする |
| T-013 | 独立検証・敵対的レビュー | ChatGPT WORK | in_review | Issue #35。coordination/audit/T-013-independent-review.md を提出(PR #37)。指揮官・Museの確認待ち |
| T-014 | 【出力仕様】最終予想は5頭選定＋印付け | Claude Code | open | 仕様は coordination/specs/output-format.md で確定済み（◎○▲△△、モデル確率順）。T-001 の出力層として実装する |
