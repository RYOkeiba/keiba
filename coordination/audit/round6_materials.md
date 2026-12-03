# T-026 第6ラウンド 再監査の材料（対象 head 固定）

- 対象 head: **44ef99ef7de0e4240ba25a7542ffebd81003facb**（ブランチ fix-stat-holm、PR #191）
- 再監査の発注: 補佐が行う。本書は材料のみ。
- ゲート状態: BLOCKED 維持。仮説採否・本番昇格の禁止は継続。本番 manifest は 377b7dd のコード版のまま据え置き（BOARD 記録済み）。

## 修正の対象と状態

| 件 | 状態 | 内容 | 証拠 |
|---|---|---|---|
| FAIL1 推定対象の不一致 | 修正済み | 検定の平均をレース均等に合わせ、分散は有効独立単位数 n_eff = 1/Σw²。ゲートの定義は未変更 | t001_contract.py の FAIL1-COUNTEREXAMPLE（新 p=1.0、昇格 False。旧式の再現 p=0.0332） |
| FAIL2 依存の実測検証 | 判断待ち（設計・判断事項へ格下げを求める） | 下記の「FAIL2 の位置づけ」を参照 | BOARD「FAIL2 の位置づけ」節、台帳 numeric_correction |
| FAIL3 dir_fd バイパス | 修正済み | dir_fd 指定時は /proc/self/fd の実パスを基点に検査。predictor は照合済みの読み取り専用コピーから実行 | isolated_predictor.py の DIRFD-DENY-EVIDENCE。修正前の worker では probe が漏れることを確認済み |
| FAIL4 評価窓の定義 | 判断待ちで分離（コードは触らない） | 台帳の known_open_decision（FAIL4-FUNCTIONAL） | 台帳 |

## FAIL2 の位置づけ

- 7.2754%（298/4096）は仮定ベースの組合せ値で、実測ではない（X~Binom(12,1/2) と「昇格する標本がちょうど X=9,10,11」を仮定）。監査記録は要約のみで、生成スクリプト・各レース値・ブロックサイズ・符号の割当順は保存されていない。
- 現時点の唯一の実測（本リポジトリの列挙、等大ブロック、X=12 は同符号ガードで拒否）: 昇格は v=6 の X=11 のみ、0.2930%（alpha 1.6667% 以下）。
- 判定: 未確定。
- 監査側への求め: (a) 再現可能な DGP と証拠（生成スクリプト・乱数種・ブロックサイズ）の提示、または (b) FAIL2 を設計・判断事項へ格下げ、のどちらか。
- 残件（持ち主判断）: 依存モデルの宣言と独立単位の定義。CLUSTER_UNIT / MIN_CLUSTERS と統合。

## CI の隔離証拠経路

- .github/workflows/regression.yml の T-026 ステップは、ログを t026-evidence.log に保存し、artifact `t026-isolation-evidence` として残す（if: always）。
- 監査環境（unshare 不可）では隔離の end-to-end が実施できないため、この artifact を証拠とする。
- 対象 head の CI 結果と artifact の URL は、確定後に本書へ追記する（現時点の check-runs は未開始）。

## 実行済みの selftest（44ef99e 時点のローカル）

- t001_contract.py --selftest: 通過
- isolated_predictor.py --selftest: 通過（NETWORK-DENY / FS-DENY / DIRFD-DENY / INSIDE-CONFIG の証拠行）
- alpha_factory/guillotine.py --selftest: 通過
- backtest_batch.py --selftest（sudo）: 通過

## 変更範囲の確認

- 凍結パス（methodology/ data/races/ scripts/ ml_pipeline/race_db.py）は origin/main に対して差分 0。

## FAIL2 決着（追記）
- 監査の再構成 DGP（潜在12ブロック×8四半期×5レース、G=96）の完全ゲート列挙: v=6.0 で昇格は X∈{9,10,11}、298/4096=7.2754%（m=1,3,10 で同じ）。v=6.2147 では m=1 のみ 19.36%、m≥3 で 7.28%。
- 判定 FAIL は不変。v と Holm の family 数は監査記録に無く、確定できない。
- 材料: coordination/audit/fail2_settlement.py と fail2_settlement.json（4096 列挙の再現スクリプト）。

## CI 再発火の注記（参謀、2026-12-03）
- 対象 head の check runs が未発火だったため、コードを変更しない docs のみの追記で CI を再発火させた。監査の対象コードは 44ef99e に固定し、この追記による head の変更は監査対象に含めない。
