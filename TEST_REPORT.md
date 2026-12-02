# TEST_REPORT（追記のみ。数値はスクリプト出力が正）
## 2026-12-02 自己テスト
下記の実行結果は本ファイル更新時に追記する。
- ml_pipeline/betting/{probability,tickets,allocation,strategies}.py と payouts_full.py/backtest.py の --selftest: すべてOK（strategies は22戦略）
- 実データ再実行: 評価126レース/除外0。凍結パス（methodology/ data/races/ scripts/）の git diff --stat: 0行
- 見送り許容版: EV_SKIP_100 購入9R/見送り117R、EV_SKIP_105 4R/122R、EV_SKIP_110 3R/123R、EV_SKIP_120 は購入0R。標本が極小でROI比較は不可
- 2026-12-02 ◎複勝系5戦略を追加。自己テスト全OK、126R再実行、凍結diff 0。複勝◎83%/単勝◎59%（仮想・推定）
- 2026-12-02 ★複勝4戦略を追加。自己テスト全OK、126R再実行、凍結diff 0
- 2026-12-02 案Cの実地テスト: 安全なworkflow変更(workflow_dispatch追加)は承認なしでpush成功（PR #131、CI成功）、contents: write の追加は遮断を確認
- 2026-12-02 SAFE系8戦略追加（39戦略）、plan_builder 自己テストOK、凍結diff 0
