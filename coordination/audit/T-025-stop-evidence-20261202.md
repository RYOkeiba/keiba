task=T-025 scope=完成・停止根拠の照合 date=2026-12-02 owner=cx reviewer=Muse
src=main@b230ac1ca5dc2d6fba5afc0b7716c7b0397d5ff5 criteria=coordination/specs/completion-criteria.md
src1=ml_pipeline/alpha_factory/experiments.jsonl rows=77 proposed=74 preregistered=3 result非null=0 batch=AF-FIXED-V1-B1/B2/B3 独立3バッチ連続SURVIVORゼロの実績=台帳から立証不可
src2=ml_pipeline/alpha_factory/backtest_runs.jsonl events=2 unique_run=1 run_id=9216330cb1e4a5ae method=none hypotheses=2
src3=ml_pipeline/alpha_factory/provisional_runs/run1.json 照合=run_id・spec_sha256一致 窓別レース数・モデル対市場平均差=10/10一致 結果区分=candidate 取得時刻=仮置き 確定オッズの予測時利用可否=未検証
結論=run1の記録間整合は合格 終了根拠への転用は棄却 未使用Lockboxでの最終比較=上記台帳に証拠なし データ枯渇の実績=未確定 定期作業=継続
再照合手順=experimentsのstatus別件数・result非null件数を集計→backtest_runsをrun_idで対にする→run1.results[h][i].n_racesとstats.mean_diff_model_minus_marketをend.window_stats[h][i]と照合
残件=alpha-factory-summaryの独立バッチ別実績・実行順・対象snapshotの照合 artifact内容=今回未検証 src4=.github/workflows/alpha_factory.yml

src=main@5bb5c7591b478ba5b4548ac82c0ee14b0693c8e4 .github/workflows/alpha_factory.yml:Safe skip summary fixture=research_key:fixture,completed_batches:1,zero_streak:1 方法=本体Python抽出・出力を次回previousにコピー×3 結果=全3出力SKIPPED_NO_CACHE、completed_batches=1、zero_streak=1 判定=artifact件数から独立3バッチを数える方法は棄却 手順=executionとresearch_keyを確認し実行履歴で別バッチを照合 skipで過去の連続数をリセットしない 実artifact=未照合 reviewer=Muse
