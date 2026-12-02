# token-and-safety（常時有効ルール）

## 読み込み・出力
- ファイルは対象を名指しして読む。大きいファイルは offset/limit、`grep -n`、`tail`、`git diff` の差分で必要箇所だけ抽出する。丸ごと大量読み込み・不要な探索は禁止。
- ログ確認は `tail -n` / `grep` のみ。生のJSONLトランスクリプトやキャッシュJSON全文を読まない。
- 完了報告は「結論」と「証跡表」だけ簡潔に出す。経緯の物語は書かない。

## 実行
- `sleep` ポーリング禁止。コマンドはフォアグラウンドで同期実行する。長時間ジョブのみ `run_in_background` を使い、完了通知を待つ。
- netkeibaへのフェッチは常に単一プロセス。既存キャッシュで足りる作業で再フェッチしない。

## 変更範囲
- 本番系 `methodology/` `data/races/` `scripts/` は変更禁止。完了前に `git diff --stat -- methodology/ data/races/ scripts/` が空であることを確認する。
- ガードレール（`evaluate_pdca_adoption` の閾値）の緩和、テストの削除・無効化・期待値書き換えは禁止。
- 探索（閾値・オッズ上限・ハイパーパラメータ選定）は Train内側/Valid のみ。Test結果を見て選ばない。

## 数値と検証
- 数値計算（ROI・シャープ・確率）は暗算せず、必ずスクリプト実行の出力を正とする（`scripts/compute_backtest_stats.py` 経由）。
- 変更後は該当ファイルの自己テスト（`python3 <file>.py`）と `git diff --stat` を必ず確認する。

## Git
- commit・push・マージは三核の自律運用に委任する（2026-12-01 持ち主指示で承認条項を削除）。main への直接 push は解禁（持ち主決定 2026-12-02、参謀伝達）。ブランチ＋PR は任意。凍結対象（methodology/ data/races/ scripts/ race_db.py）の差分0は引き続き必須。
- 本番切替は持ち主の判断事項のまま。
