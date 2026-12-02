# HANDOVER（再開手順）
1. CLAUDE.md → AGENTS.md → PROJECT_STATE.md → coordination/TASKS.md を読む
2. \`git fetch\`、open PR/Issue 確認、ブランチは cc-* で作業（main への直接 push は解禁。凍結対象の差分0を確認すること）
3. 凍結: methodology/ data/races/ scripts/ の diff は 0
4. 自己テスト: \`python3 ml_pipeline/betting/<file>.py\`、\`python3 ml_pipeline/betting/backtest.py --selftest\`
5. 公開: monitor/** を main にマージすると deploy_monitor.yml が公開
6. 秘密は表示・コミットしない。実馬券・外部支払いは行わない
7. 注意: ml_pipeline/betting/payouts_full.py は引数なしで実行すると netkeiba の取得を始める。自己テストは必ず --selftest を付ける（取得は単一プロセスのみ）
