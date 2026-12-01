# TASKS（三者連携タスク台帳）

規則は coordination/PROTOCOL.md。状態: open / claimed / in_review / done / blocked。行の編集は指揮官と当該担当のみ。

| ID | タスク | 担当 | 状態 | 備考 |
|---|---|---|---|---|
| T-001 | 【epic】完全独立した競馬予測システムの構築 | Claude Code | claimed | 2026-12-01分解済み。完成基準は`coordination/specs/completion-criteria.md`に事前登録済み。子タスクT-001-1〜4参照 |
| T-001-1 | オッズ軌跡特徴量の設計とリーク監査 | ChatGPT WORK（監査着手） | claimed | collection_pipelineのPhase1〜3スナップショット(fetched_at<post_time監査済み)を主情報源とする。合成データでのリーク検査必須。取得手段・頻度はGemini調査2(BOARD参照)の構成案(単勝第一優先、発走30分前から取得、30〜5分前60秒間隔・5分前以降10〜30秒間隔)を反映する。JV-Link(JRA公式、Windows/COM前提)は現行Linux/GitHub Actions基盤と非対応のため別ノード検討、netkeibaは補助・監視のみで正本データ源にしない、地方競馬は場を絞った自前ポーリング |
| T-001-2 | 探索エンジン構築(Lockbox隔離＋統計的ガードレール) | Claude Code | claimed | alpha_factoryのlockbox.py/guillotine.pyを流用、または同等の保証を新規実装。探索はTrain/Valid相当のみ |
| T-001-3 | 最終検証ハーネス(未使用将来データ、対数損失基準) | Claude Code | claimed | completion-criteria.mdの主指標・副指標・終了条件どおりに実装。実行は別系統(cxまたはMuse)が検証してから結論を確定 |
| T-001-4 | 出力層の統合(5頭＋印＋理論) | 未定 | open | T-014(output-format.md)の仕様をそのまま出力する。T-001-3の結論確定後に着手 |
| T-001-6 | H-TRAJ（オッズ軌跡）スナップショット収集の設計 | Claude Code | in_review | 2026-12-01 21:32 対象は JRA・G3以上のみ（NAR 中止）。サンプル見積もり: coordination/specs/sample-plan-jra-g3.md。2026-12-01 20:51 持ち主承認: Windowsノード・JRA-VAN(月額2,090円、契約は参謀経由で持ち主へ手続きを上げる)、NAR含む、収集停止（PR #56）。実装は設計レビュー後。 | `coordination/specs/h-traj-design.md`。JRA=JV-Link(Windows必須)、NAR=場別ポーリング、netkeibaは補助のみ。取得は発走30分前から、30〜5分前60秒間隔・5分前以降10〜30秒、cutoff(fetched_at<cutoff)厳密監査。実装は持ち主判断(Windowsノード・NAR対象)の後。検証依頼: ChatGPT WORK（別系統）で設計の穴を検証すること |
| T-020 | 【常設】自己改善サイクル（観察→選択→実行→別系統検証→台帳記録→手順改訂→次へ） | Claude Code（指揮官） | claimed | 持ち主発令 2026-12-01 21:01。停止条件または完成基準まで自律循環。報告は検証済みの節目・異常・持ち主判断のみ。利用枠の停滞は他核へ寄せる。
| T-020-1 | 開催無しの日の404対応（build_alpha_data の停止原因） | Claude Code | in_review | PR #61 で main 反映。開催一覧の404は2回連続のみ空日扱い。build 再開（dispatch）は Muse または持ち主（本トークンは403）。
| T-020-2 | H-TRAJ 仮説1-1 の台帳化（Gemini 学習成果の仮説化） | Claude Code | in_review | 仮説: 発走5分前→1分前の中間オッズ変化率を加えた条件付きロジット較正は、確定オッズ単独より対数損失を有意に低減（95%CI上限<0）。プラセボ: 5〜30分前の変化率で改善しないこと（CI が0を含む）。中間ゲート: 200〜500レースで平均CLV≥+2%（片側α=0.05）。事前固定値は h-traj-design.md §9。ledger.py の既存スキーマは ROI 前提で、データ期間が無いと登録できないため、台帳スキーマ拡張（収集段階の仮説）を Muse へ要請する。
| T-021 | GitHub Actions へのパイプライン内包（決定論的処理のみ、LLM API 不使用） | Claude Code（設計・実装）／Muse（dispatch と承認の取り次ぎ） | in_review | 設計 `coordination/specs/actions-pipeline.md` 本体 merged。ウォッチドッグ `pipeline_watchdog.yml`（3時間ごと、一時障害のみ・24時間3回まで）は、持ち主の 2026-12-01 承認（パイプライン内包の決定に含まれる）により承認済み。新権限（issues: write）は含めず、結果はジョブサマリーへ出す。push はブランチ cc-pipeline-watchdog（00dd3cd）に待機、push ガードの阻止により未実施。分数予算は定常 約870分/月（根拠は設計書 §4）。 |
| T-022 | 過去レースへの新システム適用（事後生成のバックテスト）と旧実績との別枠表示（表示は coordination/specs/backtest-dashboard.md に準拠） | Claude Code（生成・表示）／ChatGPT WORK（リーク監査）／Muse（表示の実画面検証） | blocked | 依存: (1) Release alpha-factory-data-v1 の公開（build 連鎖が進行中、現在 in_progress。完了後に公開）、(2) 新システムの初回モデル結果（探索の初回実行。台帳に結果なし）。対象: 精算済み8件と菊花賞。発走前時点のデータのみ使用（結果・確定後情報の混入禁止）。表示: 旧実績と混ぜず、「新システム・バックテスト（事後生成）」の別枠。精算は ticket-format 標準配分と確定オッズ、対数損失の市場比較を併記。実地の予想と誤認させる表示は禁止。 |
| T-002-8 | モニター過去4レース・遡及精算の実画面検証 | Claude Code | in_review | 遡及精算(ticket-format標準)は cx の T-002-6/#50/#53 で実装済み。指揮官は data/races 印との照合・netkeiba 払戻との照合（全8レースの着順・ワイド・3連複・単勝）を実施し一致を確認。ライブ画面で馬名・開催地・HIT/MISS・買い目明細を確認済み（BOARD参照） |
| T-002 | 【epic】モニター用 育成ゲーム風アプリの発展 | Claude Code | claimed | 既存モニターが土台。T-001 と同一データ層で完全同期。モニターは表示専用。子タスクT-002-1〜2参照 |
| T-002-1 | 5頭＋印(◎○▲★△)＋理論の表示対応 | Claude Code | in_review | RaceCard.jsxの印序列を新仕様に修正(5頭まで表示)、RaceDetailSheetに理論(タグ・根拠・反証条件)表示と「印未確定」の明示を追加。表示層のみ、予測側ロジック無変更。`npm run build`成功を確認済み |
| T-002-2 | 過去4レース(JC・マイルCS・東京スポーツ杯・エリザベス女王杯)の履歴追加 | Claude Code | in_review | `monitor/public/historical_supplement.json`(data/races/の外)に出典明記で格納、`useDashboardData.js`でrace_id重複を避けて合算表示。data/races/・race_db.py・export_monitor_data.pyは無変更 |
| T-002-3 | 過去4レースの欠落補完(結果/HIT・MISS・馬名・開催場・距離) | Claude Code | in_review | 参謀の実画面検証(19:20)で指摘。結果データ未格納(着順・HIT/MISS表示)・馬名全頭未取得(開催場・距離も)。netkeiba等の公開結果で補完、補完不能分は推測で埋めずBOARDに理由記録。完了報告は実画面での結果表示確認をもって行う |
| T-003 | PDCA#16 評価スクリプト run_pdca16.py の作成・自己テスト・PR化 | Claude Code | done | PR #23 で main 反映済み（ml_pipeline/run_pdca16.py +292、1ファイルのみ、本番ロジック差分0を指揮官が検証）。本実行は対象外 |
| T-004 | 精査レポート Issue #19 へのスナップショット結果 追記文の作成と投稿 | ChatGPT WORK | done | 文案は ChatGPT がブランチ cc-issue19-snapshot-note / 780e531 で作成（handover/issue-19-alpha-data-snapshot.md）。投稿は指揮官が実施（Issue #19 コメント 7303685979） |
| T-005 | 三者連携レイヤー（coordination/）の設置 | Muse | done | PR #25 で main 反映済み |
| T-900 | 【システムテスト】連携一往復の確認 | Claude Code | done | 合格。記録は coordination/tests/T-900.md（cc のローカルコミット 0e02fc0 の内容を指揮官が PR 化）。詳細は BOARD の結果記録 |
| T-010 | 【epic】全システム・全アプリ精査と最効率化 | ChatGPT WORK（統合報告）／Muse（最終検証） | in_review | coordination/audit/T-010-integrated-audit.md。Muse の確認待ち。 |
| T-011 | 全コンポーネント棚卸し（リポジトリ＋定常ジョブ） | Muse | done | coordination/audit/T-011-inventory.md（v1） |
| T-012 | 実装精査（重複・無駄・計算量・古い経路） | Claude Code | in_review | 2026-12-01訂正: 従前の記載（`cc-t012-audit`/`2a52fea`）はブランチ・コミットとも実在せず、指摘内容も未作成だった（phantom記録、BOARD参照）。指揮官が実際に精査し直し、指摘4件を`coordination/audit/T-012-findings.md`へ記録（`cc-t012-audit`実ブランチ、PR #39でmain反映済み）。claim重複の`cc-t012-claim`は複数の既存ファイルを削除する古いmain基準のブランチであり不採用・マージしない。検証はcxまたはMuseが実施してからdoneにする |
| T-013 | 独立検証・敵対的レビュー | ChatGPT WORK | done | 持ち主確認済み。Issue #35、PR #37、coordination/audit/T-013-independent-review.md。 |
| T-014 | 【出力仕様】最終予想は5頭選定＋印付け | Claude Code | done | 仕様は coordination/specs/output-format.md で確定済み（◎○▲★△、序列◎＞○＞▲＞★＞△、PR #38でmain反映済み）。実装はT-001-4で行う |
| T-002-4 | モニター履歴・新フォーマット遡及精算の引き継ぎ | ChatGPT WORK | in_review | PR #48 を Pages に公開済み。8/9件精算、Muse の画面確認待ち。 |
| T-001-5 | 12/5–6 JRA重賞の暫定予想・ロック・事後精算 | Claude Code（生成・実装）／ChatGPT WORK（独立照合） | open | 土曜朝JSTまでに中山ステイヤーズS（GⅡ）・阪神鳴尾記念（GⅢ）、日曜朝JSTまでに中京チャンピオンズC（GⅠ、優先）。各レース発走前にタイムスタンプ付きで確定し編集禁止。Museが実画面とロック時刻を検証。[JRA公式日程](https://www.jra.go.jp/datafile/seiseki/replay/2026/jyusyo.html)。予想と買い目を同じコミットでロックし monitor へ配信。 |
| T-002-5 | 遡及精算パネルの回収率（ROI）表示 | ChatGPT WORK | in_review | 対象は精算済みレースのみ。Muse が公開画面を検証。 |
| T-010-1 | 未割当タスクと2026-12-01時点の残作業の棚卸し | ChatGPT WORK | in_review | T-001-1を監査着手、T-001-2〜4の依存条件を BOARD と統合報告に記録。 |
| T-024 | 【運用原則】On-the-Job Training（実務の結果を振り返り、仮説・仕様の改訂へ直結させる） | 全核（指揮官が運用） | open | 持ち主指示 2026-12-01 21:34。週末の暫定予想・過去レースのバックテスト・日々の精算の結果ごとに、誤差分析を ml_pipeline/alpha_factory/LEARNING_LOG.md へ追記する（追記のみ）。Gemini の調査学習は補助とし、実務の失敗と成功を優先して次の実験選択に反映する。事前固定の基準は変更しない。ChatGPT・Gemini へ周知する。 |
| T-002-6 | レース詳細にAI買い目と統一精算を表示 | ChatGPT WORK | done | PR #53をMuseが実画面で検証済み。 |
| T-002-7 | 戦績カードの遡及精算表示と上部の旧方式ラベル | ChatGPT WORK | in_review | 詳細・収支と共通の金額を表示し、上部は旧方式の戦績と明示。 |
| T-025 | バックテスト駆動の進化（常設。JRA・G3以上、一巡: 事前登録→実行→評価→誤差分析→次仮説） | Claude Code（指揮・実装）／ChatGPT WORK（別系統検証）／Gemini（仮説供給） | blocked | 持ち主指示 2026-12-01 21:35。前提: データ Release alpha-factory-data-v1 の公開（build 連鎖の完了後）。手順と規律は coordination/specs/backtest-loop.md。勝者は候補にすぎず、最終判定は未使用将来データのみ。 |
| T-026 | バックテスト態勢の構築・効率化（棚卸し、分割固定、実行前の漏れ検査、特徴量の1回計算、一括評価） | Claude Code | in_review | 棚卸しと不足は coordination/specs/backtest-infra.md。実装: ml_pipeline/backtest_batch.py（自己テスト済み）。不足: ticket-format の Python 版、台帳への自動追記（スキーマ拡張待ち）、GitHub Actions のマトリクス分割（.github 変更の承認待ち）、全範囲の実行（Release 待ち）。 |
| T-023 | NAR 関連作業（軌跡収集・公式系取得の検討） | — | cancelled | 2026-12-01 21:32 持ち主決定により中止。対象は JRA・G3以上のみ |
| T-026-V3 | バックテスト基盤 第3ラウンド修正の再々検証 | ChatGPT WORK | open | 対象=PR #83@085a9e2。検証=PR #99 の致命3件（判断時刻欠損・窓外 cache・締切同時刻）の解消、自己テスト偽陽性の有無、残項目（多重比較の補正実行・完全再現性・cache 分離）の扱い。再現=PYTHONPATH=ml_pipeline python coordination/audit/T-026-bc01503.py。結果は coordination/audit/ に記録。gate=合格まで仮説判定への使用不可。依頼者=Claude Code |
| T-026-V4 | バックテスト基盤 第4ラウンド修正の検証 | ChatGPT WORK | open | 対象=コミット e40e0e1652554801f621236657f1a45a6ae89789（push は持ち主の承認待ち。承認後に PR #83 へ反映）。内容=cache の再検証（verify_cache）、post_time 束縛、全時刻フィールド検査、指紋に着順・市場値を含める、selftest の -O 拒否。注意=反例スクリプト T-026-bc01503.py はレコードに post_time が無いため新仕様で先頭から拒否される。post_time を足して再実行すること。Claude系内の暫定レビュー（leak-reviewer）の FAIL（N1〜N5）への対応版。独立検証は本タスク。依頼者=Claude Code |
| T-026-G1 | リーク防止パターンの調査（特徴量の時刻束縛・データ指紋・cache 検証の設計） | Gemini | open | 観点=(1)特徴量の取得時刻を発走時刻・判断時刻へ束縛する実務パターン (2)データ指紋に結果・市場値を含めるべき範囲 (3)キャッシュ偽装・クロージャ経由の採点データ到達の防ぎ方。成果は収集箱 Doc に「## 日付 角度/出所」で追記（敬語禁止・常体）。参謀が整理して TASKS へ。依頼者=Claude Code |
| T-026-V5 | バックテスト基盤 第5ラウンド修正の検証（評価窓内の時点分離） | ChatGPT WORK | open | 対象=PR #83@e2a4b4e6d26bf411448aea33013f4076a8cd46d5。修正=評価窓内のレースを判断時刻順に1レースずつ予測し、見える cache を学習期間とそのレース自身に限定。確認=coordination/audit/T-026-r4-probe.py（隠れていれば AssertionError、漏れなら Observed）。暫定実行 run1 は第5ラウンド版で再実行し、窓別 ΔLL 平均が完全一致（影響なし）。注意=T-026-bc01503.py は post_time を足して実行。結果は coordination/audit/ へ。依頼者=Claude Code |
| T-027 | ChatGPT通常チャット4件の仮説本文を収集箱 Doc に列挙して追記（季節・開催周期、データ工学、馬場・血統、騎手・調教師） | ChatGPT WORK／参謀 | open | 現状=各チャットの Doc 追記は要約のみ（仮説12件ずつ）で、H01〜H12 の本文と反証条件が無く台帳に登録できない。依頼=「## 日付 角度/出所」の下に、H01〜H12 を1件ずつ（本文・反証条件・必要データ・無料取得可否）で追記。受領後 Claude Code が候補として台帳へ登録（PR）。依頼者=Claude Code |
| T-026-V6 | バックテスト基盤 第6ラウンド修正の検証（PR #109 の F1〜F4・M1・M2 への対応） | ChatGPT WORK | in_review | 対象=PR #83@9c5b2da53c948183907601ca5e428fba01253442。修正=F1 判断時刻より前に結果確定した学習ラベル・特徴のみ／F2 予測の返り値のキーを当該レースの出走馬と完全一致に限定／F3 source 必須・結果系の出所拒否・ネスト時刻検査（クロージャ経路は未解決、プロセス分離が必要）／F4 判断・発走・結果確定時刻を指紋に含める（分割仕様 sha256 は 7fcfccb8…230c に変更）／M1 cache 指紋失敗も台帳に記録／M2 反例を回帰テスト化。再現=既存 probe に source='snapshot' を足して実行。結果は coordination/audit/T-026-r6.md。依頼者=Claude Code |
