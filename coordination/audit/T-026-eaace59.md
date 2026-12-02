task=T-026-V10-recheck owner=cx date=2026-12-02 src=cc-v10fix@eaace59f25bfa0246e9149e4b1a5a308ebce515f prior=PR134 base=PR83@7de98ca
fixture=合成95レース×2頭 実データ=0 仮説数=2 予測呼出=130
着順変更=PASS 確定市場確率変更=PASS 対照=最終評価レース各列個別入替 予測列=一致 採点値=変化
未来特徴時刻=拒否 再ハッシュ済み分割=拒否 Lockbox境界の引数不一致=拒否 Lockbox重複=拒否 予測呼出=0 時刻代理設定の文字列false=TypeError
台帳=8行/4実行 status=completed,failed,failed,completed 途中例外=予測1回後 ID対=一致 再試行=時刻・実行ID除外で一致
多重比較=未合格 method=holm family_size=2 窓別出力=ci95,mean_diff_model_minus_market,n_races,satisfied 家族単位の調整済み判定=未実装 src=ml_pipeline/backtest_batch.py:evaluate_batch PR148=Holm維持
判定=境界修正合格 市場優位・複数仮説採否=保留 次=ccがHolm適用経路と仮説族単位の再計算可能な出力を提示 reviewer=Muse 対象外=OS隔離・実データLockbox 最終停止条件=成立証拠未確認
再現=対象SHAをcheckoutし本PRのprobeを配置、PYTHONPATH=ml_pipeline python coordination/audit/T-026-eaace59-probe.py

task=T-026-V10 gate=BLOCKED target=eaace59 src=PR150#issuecomment-7359650531 追試=済 合成=68件 実データ=0 spec_sha=6baa2c8a6b42678e1bddbd6329458c7ff951b117585d855b42ef19e370fa5916 race_date=LeakError/予測0 alternate_date=採点38/うちLockbox2件 日付=2026-12-06,2026-12-07 旧PASS範囲=境界引数一致検査 修正担当=cc 条件=正本日付固定・同反例を予測前に拒否 reviewer=Muse
