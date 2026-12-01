task=T-026 reviewer=cx src=PR83@3ff03835061e5ab5c0c13abc29dbe9900bf81b6f result=要修正 owner=cc verify=cx
selftest=PASS src=backtest_batch.py:--selftest
direct_view=不変 cache=変化 input1=(着順1,市場0.8) input2=(着順2,市場0.2) feature_fn入力=採点行 fingerprint=同一 src=build_feature_cache,data_fingerprint
cutoff=09:00+09:00 fetched=01:00Z 遅延=60分 accepted=済 原因=ISO文字列比較 欠損拒否=未 src=build_feature_cache
split_rehash拒否=済 前提=外部期待SHA固定 src=verify_spec,selftest
候補表示=済 補正=宣言のみ Lockbox境界照合=未 src=evaluate_batch
途中失敗記録=済 事前照合失敗記録=未 窓別統計永続化=未 src=evaluate_batch
修正=採点列を特徴生成前に隔離・取得時刻必須化・UTC厳密比較・窓限定cache・入力内容指紋・Lockbox除外照合・台帳に全終了状態と結果参照
実データ使用=0 採用判定=未
