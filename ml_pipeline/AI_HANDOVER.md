
## 現状と次の作業（2026-12-01更新、Museによる精査・整備）
2026-11-30時点の「次にやるべきこと」は、その後の実施で次のとおり消化された: discovery は実装済み、PDCA#8〜#14 は完了（全て不採用）。古いリストは履歴として残すが、今後の作業は本節を正とする。

### 現状（2026-12-01、精査 Issue #19 の確定事実）
- 研究系の確定結論: モデルは市場に対して統計的優位性を示していない（対数損失でも市場未満）。ラベル是正（#12〜#13）後も不変。
- 本番系: 手法 v1 は単勝固定（◎単勝5,000円）。次回改訂ゲートは 2027-01。
- アルファ工場（ml_pipeline/alpha_factory/）: 台帳・提案・最終検証・買い目構築（ticket_builder、PDCA#16）・学習カリキュラム（STUDY_PLAN.md）・日次学習ログ（LEARNING_LOG.md）を整備済み。main での探索 run は未実行で、snapshot release（alpha-factory-data-v1）の有無が前提条件。
- 同時編集: AGENTS.md のプロトコルが正本（担当: Muse=alpha_factory、Claude Code=ml_pipeline研究系、ChatGPT=methodology/レビュー）。

### 次の作業（優先順）
1. snapshot release の作成と初回 schedule run の実績化、台帳への取り込み。
2. PDCA#16 の払戻キャッシュ評価（事前登録済み、ticket_builder の券種別ROI vs 人気基準）。
3. H-TRAJ（オッズ軌跡）の事前登録ドラフト — スナップショットが数百レースに達したら実施。
4. 収集 dispatcher（5分間隔）の扱いは持ち主の判断待ち（精査 Issue #19 の高重要度所見）。

## 現状と次の作業（2026-12-01更新、Museによる精査・整備）
2026-11-30時点の「次にやるべきこと」は、その後の実施で次のとおり消化された: discovery は実装済み、PDCA#8〜#14 は完了（全て不採用）。古いリストは履歴として残すが、今後の作業は本節を正とする。

### 現状（2026-12-01、精査 Issue #19 の確定事実）
- 研究系の確定結論: モデルは市場に対して統計的優位性を示していない（対数損失でも市場未満）。ラベル是正（#12〜#13）後も不変。
- 本番系: 手法 v1 は単勝固定（◎単勝5,000円）。次回改訂ゲートは 2027-01。
- アルファ工場（ml_pipeline/alpha_factory/）: 台帳・提案・最終検証・買い目構築（ticket_builder、PDCA#16）・学習カリキュラム（STUDY_PLAN.md）・日次学習ログ（LEARNING_LOG.md）を整備済み。main での探索 run は未実行で、snapshot release（alpha-factory-data-v1）の有無が前提条件。
- 同時編集: AGENTS.md のプロトコルが正本（担当: Muse=alpha_factory、Claude Code=ml_pipeline研究系、ChatGPT=methodology/レビュー）。

### 次の作業（優先順）
1. snapshot release の作成と初回 schedule run の実績化、台帳への取り込み。
2. PDCA#16 の払戻キャッシュ評価（事前登録済み、ticket_builder の券種別ROI vs 人気基準）。
3. H-TRAJ（オッズ軌跡）の事前登録ドラフト — スナップショットが数百レースに達したら実施。
4. 収集 dispatcher（5分間隔）の扱いは持ち主の判断待ち（精査 Issue #19 の高重要度所見）。
