# AI_HANDOVER.md — 別AIセッションへの引き継ぎ用・完全説明書

このドキュメントは、本リポジトリ・本セッションの状況を何も知らない別のAI
（別のClaude Codeセッション、または他のAIエージェント）が読んで、作業をそのまま
引き継げるようにするための完全な説明書である。2026-11-30、持ち主の明示的な依頼
により作成した。以後の更新は、状況が大きく変わった時点で追記すること。

## 目次
1. [このセッション(Claude Code)自体について](#このセッションclaude-code自体について)
2. [リポジトリ全体像(本番系とml_pipeline/の関係)](#リポジトリ全体像本番系とml_pipelineの関係)
3. [ml_pipeline/ システムの全体像](#ml_pipeline-システムの全体像)
4. [ファイル別の役割詳細](#ファイル別の役割詳細)
5. [データフロー](#データフロー)
6. [現在の進捗状況(2026-11-30時点)](#現在の進捗状況2026-11-30時点)
7. [既知のバグ・教訓(繰り返さないこと)](#既知のバグ教訓繰り返さないこと)
8. [このセッションで持ち主と確立した運用ルール](#このセッションで持ち主と確立した運用ルール)
9. [次にやるべきこと](#次にやるべきこと)

---

## このセッション(Claude Code)自体について

- **実行環境**: Anthropicのクラウド型Claude Codeセッション(`claude.ai/code`)。
  コンテナは使い捨てで、セッション終了・アイドルで破棄される。永続化したい
  変更は必ずgit commit(+push)すること。
- **モデル**: `claude-sonnet-5`(Claude Sonnet 5)。effort levelは`high`。
- **対象リポジトリ**: `https://github.com/RYOkeiba/keiba`(GitHub、
  `mcp__github__*`ツール経由でアクセス、通常の`gh`/`git`リモート直叩きはできない)。
- **作業ブランチ**: `ccr-cd15a63f-tfqv8i`。このブランチで作業し、このブランチに
  のみpushする(他ブランチへの無断pushは禁止)。
- **クラウド環境(network profile)**: `keiba-netkeiba-backfill`
  (`environment_id=env_01EV9CnUswepUVbSeyhCorox`)。デフォルト環境には
  netkeiba系ホストへのアクセス許可が無い(403で確認済み)ため、この専用環境
  (`race.netkeiba.com`・`db.netkeiba.com`のみ許可)に切り替えて使っている。
  setup_scriptで`pip install scikit-learn lightgbm`を自動実行する設定が
  入っている(2026-11-29に持ち主承認済み)。netkeibaへアクセスする別セッションも
  この環境(か同等の許可を持つ環境)を使うこと。
- **permission_mode**: `auto`(確認なしで多くの操作を自律実行できるモード)。
  ただし「お金・本番切替・再起動・sudo・課金・秘密・ルール変更・cron停止・解約」
  等、リポジトリ全体のCLAUDE.mdが持ち主確認必須と定める操作、および
  このセッション内で確立した運用ルール(下記7節)は、permission_modeに関わらず
  常に守ること。
- **ツール群**: ファイル操作(Read/Write/Edit/Glob/Grep)、Bash(サンドボックス、
  `run_in_background`で長時間ジョブを裏で回せる)、GitHub操作(`mcp__github__*`)、
  スケジューリング(`CronCreate`等)、サブエージェント起動(`Agent`)、
  クラウド環境管理(`mcp__claude-code-remote__*`: `get_environment`/
  `update_environment`/`create_environment`等)。
- **このドキュメント自体に含めていないもの**: このセッションの内部システム
  プロンプトの逐語的な全文。ツール一覧・制約・運用ルールは上記の通り
  事実として要約しているが、プロンプト原文の転記はしない方針。

## リポジトリ全体像(本番系とml_pipeline/の関係)

リポジトリ全体のルールは`/home/user/keiba/CLAUDE.md`にある。要点:

- このリポジトリの本来の目的は、JRA平地重賞(G3以上)の予想を**仮想投資**で
  自動運用する本番システム(`data/races/`・`methodology/prediction_prompt.md`)。
  実際の馬券は買わない。判定日2027-04-30にAI回収率が1番人気単勝を上回るか検証する。
- 絶対ルール: 馬券・株の実注文禁止、秘密の非表示・非コミット、
  お金/本番切替/再起動/sudo/課金/秘密/ルール変更/cron停止/解約は持ち主確認必須、
  発走済みレースへの事後予想禁止、数値はClaudeの暗算でなく`scripts/`の
  Pythonコード出力を正とする。
- `methodology/README.md`に「手法変更は1・4・7・10月のみ、最大2箇所、
  結果10レース以上そろってから」という改訂ゲートがある。

**`ml_pipeline/`(このディレクトリ)は、上記の本番仮想投資サイクルとは別系統の、
統計的機械学習の実験基盤**として2026-11-29に新規構築した。

- 2026-11-29、持ち主から大規模ML学習サイクルの構築依頼があった際、
  上記改訂ゲートと抵触する可能性を提示したところ、持ち主は
  「ゲートを今すぐ超えて本番ロジックとして導入したい」と明示的に回答した
  (このセッション内のAskUserQuestionでの回答)。これにより、ml_pipeline/の
  開発自体は改訂ゲート待ちせず進めてよいことになっている。
- ただし、**本番の予想フロー(`methodology/prediction_prompt.md`)へ実際に
  組み込む変更を行う際は、その都度持ち主に個別報告すること**
  (無断で本番手順を書き換えない。CLAUDE.mdの「ルール変更は持ち主確認必須」に準ずる)。
- `data/races/*/collection.md`・`prediction.md`(判定日の検証対象そのもの)を
  ml_pipeline/の学習データに混入させることは禁止(再現性・リーク防止のため)。
  ml_pipeline/は独自に`netkeiba`から履歴データを取得し、独自キャッシュ
  (`ml_pipeline/.cache/`)に保持している。本番の`data/races/`とは完全に別物。

## ml_pipeline/ システムの全体像

**目的**: netkeibaから取得したJRA過去レース結果(2023〜2025年、3年分)を使い、
時系列リーク無しの特徴量エンジニアリング→モデル学習→EV/シャープレシオ評価
→統計的ガードレール付き採用判定、というPDCA(仮説→実装→学習→評価)サイクルを
何度も回して、「市場オッズに対して統計的優位性のある予測モデルが作れるか」を
検証するプロジェクト。現時点(2026-11-30)でPDCA#1〜#3までは「有意な優位性は
見つからず不採用」という結果が出ている(ウィナーズカース対策のガードレールが
正しく機能した結果であり、バグではない)。PDCA#4(本ドキューム作成時点で実行準備完了)
は、特徴量拡張+LightGBM導入後の最新サイクル。

**データの出どころ**: netkeiba(`race.netkeiba.com`・`db.netkeiba.com`)から
実際にHTTPフェッチして取得した実データのみ。合成・推測データをPDCA判断の
根拠にはしない(自己テストのみ合成データを使う)。

**技術スタック**: Python 3標準ライブラリ + numpy + beautifulsoup4(HTML解析)。
2026-11-29にscikit-learn・LightGBMを追加導入(環境のsetup_script経由、持ち主承認済み)。

## ファイル別の役割詳細

### データ取得・キャッシュ
| ファイル | 役割 |
|---|---|
| `fetch_historical_results.py` | netkeibaから実際にHTTPフェッチする本体。`parse_race_metadata`(等級grade/クラスclass_level/日付/馬場等をレース結果ページの`<title>`・`RaceData01`・`RaceData02`から抽出)、`parse_race_result_html`(`table#All_Result_Table`にスコープを絞った結果テーブル解析)、`fetch_race_ids_for_date`(`db.netkeiba.com/race/list/{date}/`からJRAのrace_id一覧を取得、`BASHO_CODE_NAMES`(01〜10)で地方競馬を除外)、`backfill()`(日付単位でインクリメンタル保存、中断・再開可能)、`cache_to_feature_rows()`(キャッシュを1走=1行のフラットな行に変換)。 |
| `run_backfill.py` | `backfill()`をCLIから実行するエントリポイント。`python3 run_backfill.py <start> <end> <request_budget>`。長時間(数時間)のバックグラウンドジョブとして実行する想定。 |
| `backfill_grade_class.py` | 2023/2025年キャッシュに欠けている`grade`/`class_level`を、**個別レースページの再取得なしに**補完するロジック。`db.netkeiba.com/race/list/{date}/`の日次一覧ページのリンク`title`属性(例:「菊花賞(GI)」「2歳未勝利」)から等級・クラスを抽出し、既存キャッシュの該当レースへ上書き(既存値がある場合は上書きしない)。個別レース結果ページ(13,000件超)ではなく日次一覧(約313日分)だけ再取得すればよいため軽量。 |
| `run_backfill_grade_class.py` | 上記のCLIエントリポイント。`day_race_index.json`に記録済みの全日付を対象に実行。 |
| `ml_pipeline/.cache/historical_races.json` | 取得済みレースのキャッシュ本体(race_id→メタ情報+horses配列)。**生HTMLは保持しない**(既知の制約。個別レースページを後から再パースし直すことはできない)。 |
| `ml_pipeline/.cache/day_race_index.json` | 日付→その日のrace_id一覧のキャッシュ。 |
| `ml_pipeline/.cache/grade_class_done_dates.json` | `backfill_grade_class.py`が処理済みの日付記録(中断・再実行時の重複防止)。 |

### 特徴量・時系列分割
| ファイル | 役割 |
|---|---|
| `time_series_split.py` | `train_valid_test_split`(日付境界での3分割)、`walk_forward_windows`(複数ウィンドウのウォークフォワード分割)、`assert_no_leak`(リーク検知)、`recency_weights`(半減期ベースの直近重視サンプル重み)。 |
| `build_features.py` | 核となる特徴量エンジン。`build_feature_matrix(target_rows, history_pool, min_jockey_rides)`が主要API。対象行(target_rows)の各行について、「対象レースの日付より厳密に前」の履歴(history_pool)だけを使って特徴量を作る(リーク防止の根幹)。O(n log n)のbisectインデックスで大規模データでも高速。クラス昇降級・距離/馬場変更・乗替り・脚質・コース補正タイム指標・交互作用項など多数の特徴量を持つ(詳細はファイル冒頭のdocstring参照)。 |

### モデル
| ファイル | 役割 |
|---|---|
| `race_model.py` | レース内softmaxロジスティック回帰(numpyのみ)。`train_race_model`/`predict_proba`。`market_prob_offset`(市場内包確率のlogitを「学習しないオフセット」として計算)+`train_race_model_with_offset`/`predict_proba_with_offset`(市場オフセット残差学習: モデルは市場確率からの"ズレ"だけを学習する)。`fit_temperature_scaling`/`apply_temperature_scaling`/`renormalize_within_race`(確率較正)。`feature_importance`。`DEFAULT_FEATURE_COLUMNS`に特徴量一覧が定義されている。 |
| `lgb_model.py` | LightGBM版。`train_lgb_model`(市場logitを`init_score`として渡すことで残差学習にできる)、`predict_proba_lgb`(予測時にoffsetを手動加算してsigmoid、レース内で再正規化)、`lgb_fit_predict_with_offset`/`lgb_fit_predict_no_offset`(walk_forward_runner用のアダプタ関数)。 |
| `walk_forward_runner.py` | `run_walk_forward(records, feature_cols, fit_predict_fn, ...)`: 複数ウィンドウで学習・評価を繰り返し、Test予測をプールして返す汎用ランナー。`fit_predict_fn`としてrace_model.py系・lgb_model.py系のどちらも差し替え可能。`full_history`引数(2026-11-29追加): 対象行を絞り込んでも(例: G3以上限定)、特徴量の履歴には絞り込み前の全データを使えるようにする。 |

### 評価・採用判定
| ファイル | 役割 |
|---|---|
| `ev_sharpe_simulator.py` | `shrink_probability`(市場確率への縮小推定)、`generate_bets_at_threshold`(EV閾値方式、argmaxは使わない)、`evaluate_pdca_adoption`(採用判定: 外れ値除外ROI改善・シャープレシオ改善・ブートストラップ信頼区間・キャリブレーション誤差上限・STD比上限の**全て**を満たさないと不採用)。 |
| `run_grid_search.py` | shrinkage×EV閾値の全組み合わせを評価するグリッドサーチ。`best_by_sharpe`。 |
| `scripts/compute_backtest_stats.py`(本番系と共用) | `roi`/`roi_excluding_max_payout`/`sharpe_ratio`/`calibration_bins`/`calibration_error`/`paired_diff_confidence_interval`。数値計算の正はここに置く原則(CLAUDE.md)をml_pipeline/にも適用し、ev_sharpe_simulator.py等はこれを呼び出すだけ。 |
| `scripts/probability_model.py`(本番系と共用) | `market_implied_probabilities`(オッズから市場内包確率を計算、控除率調整込み)。 |

### PDCA実行スクリプト
| ファイル | 役割 |
|---|---|
| `run_pdca_full.py` | 単一Train/Valid/Test分割でのPDCAサイクル(線形モデルのみ)。PDCA#1〜#3で使用。`grade_filter="G3PLUS"`でG1/G2/G3限定評価が可能。 |
| `run_pdca4.py` | **最新・本番用**。3年分をウォークフォワードで評価し、①市場オフセット残差線形モデル ②LightGBM(オフセットあり) ③LightGBM(オフセットなし) ④1番人気単勝ベースライン、の4系統を比較。全レース版・G3以上限定版の両方を出力。ウィンドウ毎の特徴量構築をモデル間で共有し重複計算を避ける設計(`build_windows_once`)。`run_one_scope`の`min_bets`引数でスコープ毎に閾値選択の最小サンプル数を調整可能(PDCA#5)。実行方法: `python3 run_pdca4.py`(所要時間: フルデータで約15〜30分)。 |
| `PDCA_LOG.md` | PDCA#4以降の実行結果・仮説・棄却理由・教訓の記録(PDCA#1〜#3は本READMEと会話履歴のみ)。新しいPDCAサイクルを行うたびに追記すること。 |

### 段階的収集パイプライン(discovery含め実体化済み、2026-11-30)
| ファイル | 役割 |
|---|---|
| `collection_pipeline/config.py` | 対象切替(`ML_PIPELINE_TARGET_MODE`="G1_G3"/"ALL")、Phase1〜3の収集タイミング定数。 |
| `collection_pipeline/db.py` | SQLiteでの状態管理(`races`テーブル=各フェーズの状態、`fetch_audit`テーブル=取得ログ、`fetched_at < post_time`のリーク監査)。 |
| `collection_pipeline/phase_windows.py` | 「今、どのレースのどのフェーズを実行すべきか」を判定するロジック。 |
| `collection_pipeline/shutuba_parser.py` | 出馬表(`race.netkeiba.com/race/shutuba.html`)の解析。実HTML確認済み(2026-11-22の実在レース2件)。`parse_shutuba_metadata`/`parse_shutuba_horses`/`fetch_shutuba_snapshot`。未来レースのオッズ・取消/除外の実表示は未確認(docstring参照)。 |
| `collection_pipeline/phase_fetchers.py` | `make_fetch_phase_fn`: shutuba_parserを使った実際のフェッチ関数。Phase3でconfig.pyの安全スキップ閾値(オッズ欠損・馬体重欠損率)を適用し、スナップショットJSONを`.cache/collection/snapshots/`に保存。 |
| `collection_pipeline/dispatcher.py` | `run_dispatch_cycle`: 上記を使ってバッチ実行するオーケストレーター。`default_fetch_phase`は`phase_fetchers.make_fetch_phase_fn`経由で**実装済み**(2026-11-30)。`run_full_cycle`でdiscovery→dispatchを1回実行。 |
| `collection_pipeline/discovery.py` | 未来レース自動発見。`race.netkeiba.com/top/race_list_sub.html?kaisai_date=YYYYMMDD`(出走登録済みのレースだけ掲載、未公開日は約1.4KBの空の殻)から`race_id`(12桁)・発走時刻・グレード(`Icon_GradeType`番号: 1=G1は実確認済み、2=G2・3=G3は**推定で未検証**、他は対象外扱い)・場(race_id5-6桁目01〜10=JRA)を抽出。今日〜+7日を走査、**6時間に1回**のみ実行(`meta.last_discovery_at`)。発走済みレースは登録しない。 |
| `collection_pipeline/run_e2e_dryrun.py` | db+phase_windows+dispatcher+phase_fetchersを結合したドライランE2Eテスト。モックfetch_fn(実HTML fixtureを返す)でネットワーク不使用。 |
| `.github/workflows/ml_pipeline_collection.yml` | 5分おきcronでdispatcherを起動するGitHub Actions設定。SQLite状態をactions/cacheで永続化。**mainにマージ済みで稼働中**(下記「運用状況」)。 |

## データフロー

```
netkeiba(race.netkeiba.com / db.netkeiba.com)
  │  fetch_historical_results.backfill()  (run_backfill.py経由)
  ▼
ml_pipeline/.cache/historical_races.json  (生データキャッシュ、HTML非保持)
  │  backfill_grade_class.py  (grade/class_level補完、日次一覧の再取得のみ)
  ▼
cache_to_feature_rows()  → 1走=1行のフラット行
  │  time_series_split.walk_forward_windows()  (時系列ウィンドウ分割)
  ▼
build_features.build_feature_matrix(target_rows, history_pool=全データ)
  │  (リーク防止: 対象行の日付より厳密に前の履歴のみ使用)
  ▼
race_model.vectorize() → 標準化済み特徴量行列
  │
  ├─ race_model.train_race_model_with_offset / predict_proba_with_offset  (①)
  ├─ lgb_model.train_lgb_model / predict_proba_lgb (offset有/無)          (②③)
  └─ (④は市場内包確率そのもの、モデル不要)
  ▼
pooled test行(model_prob付き) → ev_sharpe_simulator / run_grid_search
  ▼
evaluate_pdca_adoption()  → adopt=True/False + 理由
```

## 現在の進捗状況(2026-11-30更新・PDCA#4〜#7完了後)

- **2023/2024/2025年バックフィル**: 全完了。合計9,601レース、約132,000行(馬×レース)。
- **grade/class_level補完**: 完了。`grade`充足率は全年約4%(JRA全レース中、
  G1/G2/G3等の重賞が占める割合通りで正常。G1+G2+G3合計372レース/3年)、
  `class_level`充足率は全年95%超。
- **PDCA#4(本番、3年分ウォークフォワード、4系統比較)**: 実行完了。
  全レース版(132,026行/9,601レース)・G3以上限定版(5,513行/372レース)の
  両方で、①市場オフセット残差線形モデル・②LightGBM(offset有)・
  ③LightGBM(offset無)の3モデルとも**adopt=False**(1番人気単勝ベースラインに対し
  統計的に有意な優位性なし)。棄却理由は一貫して「STD比がガードレール(2.0倍)を
  大きく超える(3.2〜20.1倍、ウィナーズカース疑い)」「回収率差の95%信頼区間
  下限が0を超えない」。詳細な比較表は`ml_pipeline/PDCA_LOG.md`参照。
- **PDCA#5〜#7(自律改善ループ、3サイクル完了)**: いずれもadopt=Falseから
  変わらず。
  - PDCA#5(賭け方/フィルタ最適化、min_bets引き上げ): 最悪だった
    LightGBM(offset有)の極端な少数サンプル依存を改善(STD比20.1倍→10.9倍)
    したが、ガードレールは超えたまま。
  - PDCA#6(LightGBM正則化強化+内部較正): 効果なし(一部モデルは悪化)。
  - PDCA#7(展開負荷特徴量`race_pace_load_ratio`追加): **重要な方法論上の
    発見**: この特徴量は同レース全馬で同一値になるため、レース内softmaxの
    線形モデルでは数学的に予測へ影響しない(softmaxのシフト不変性。
    離散選択モデルの基本制約)。将来再挑戦する場合は、馬自身の特徴量との
    **交互作用項**として実装すること(`build_features.py`のコメント・
    `PDCA_LOG.md`に詳細記録済み)。
  - **総合結論**: 現時点でこれらのモデルを本番の仮想投資判断
    (`methodology/prediction_prompt.md`)に組み込むことは推奨しない。
- **collection_pipeline/**: 実体化完了。Subagent委任で実在レース(2026-11-22、
  G1/未勝利の2件)の`shutuba.html`を取得・構造確認し、`shutuba_parser.py`
  (パーサ)・`phase_fetchers.py`(安全スキップ判定込みフェッチ関数)を実装。
  `dispatcher.py`の`default_fetch_phase`プレースホルダを実装に置き換え済み。
  `run_e2e_dryrun.py`でSQLite状態管理・`fetched_at<post_time`監査・
  安全スキップ(SKIPPED_STALE)の実動作をドライランE2Eで確認済み。
  **discovery実装済み(2026-11-30)**: 2026-12-06(中京11R チャンピオンズC G1、
  race_id=202607040211)が一覧に掲載されていることを実サイトで確認し、
  discoveryで自動登録できることを実環境で検証済み(他日は未公開=0件)。
  G2/G3のアイコン番号(2/3)は実例が無く未検証なので、最初のG2/G3掲載時に要確認。
- **Task一覧**: #1〜#39全て`completed`。

## 既知のバグ・教訓(繰り返さないこと)

1. **O(n²)性能バグ**: `build_feature_matrix`の素朴な実装は大規模データで遅すぎた。
   bisectインデックス(`_build_sorted_index`/`_past_before`)で解決済み。
2. **履歴プール飢餓バグ**: target_rowsとhistory_poolを分離しないと、
   Valid/Testの特徴量生成がTrain期間の履歴を見られず「新馬扱い」になってしまう。
   `history_pool`パラメータの明示的分離で解決済み。
3. **共線性/符号反転バグ**: `turf_recent_avg_finish`/`dirt_recent_avg_finish`を
   別列で持つと互いに排他的すぎて係数が暴れた。`same_surface_recent_avg_finish`
   (当日のレース馬場に応じて動的に選ぶ単一列)に統合して解決。
4. **ウィナーズカース誤判定**: `evaluate_pdca_adoption`の初期版は
   ROI/シャープレシオの符号だけを見ており、的中率6.3%・STD788%という
   明らかな大穴依存をadopt=Trueと誤判定した。ブートストラップ信頼区間・
   キャリブレーション誤差上限・STD比上限の3ガードを追加して解決
   (`data/backtest/kikuka_ev_lesson.md`の実例と同じ罠)。
5. **bs4の多値クラスコールバックの罠**: `class_=lambda c: ... for x in c`は、
   `c`が複数値クラスの各トークンを個別の文字列として渡すため、文字列を
   1文字ずつ反復してしまう。`c.startswith(...)`で直接判定すること。
6. **NAR(地方競馬)混入**: `db.netkeiba.com/race/list/{date}/`はJRA以外の
   race_idも同じ形式で返す。`BASHO_CODE_NAMES`(01〜10)でフィルタ必須。
7. **RapSummary_Table混入**: `tr.HorseList`はレース結果テーブル以外
   (優勝馬のラップ分析)にも使われている。`table#All_Result_Table`に
   スコープを絞ること。
8. **チェックポイント消失リスク**: 長時間バックフィルは日付単位で
   インクリメンタル保存すること(最後に一括保存だと、タイムアウト等で
   進捗が丸ごと消える)。
9. **ウィンドウ0件クラッシュ**(2026-11-30発見): 対象レース数が
   閾値(30件)を超えていても、`walk_forward_windows`が
   `min_train_months+test_months`に対して期間が足りないと窓を0件返し、
   `assert`で落ちる。`run_pdca4.py`では`try/except AssertionError`で
   そのスコープをスキップするよう修正済み。
10. **レース単位特徴量のsoftmax不変性**(PDCA#7、2026-11-30発見): 同レース
    全馬で同一値になる特徴量(例: `race_pace_load_ratio`)は、レース内softmax
    の線形モデル(`train_race_model_with_offset`)では予測に一切影響しない
    (softmaxは全選択肢への定数加算に対して不変)。重みは0以外に収束するが
    実効果はゼロ(直接検証で確認済み)。レース単位の情報を線形/softmaxモデルで
    活かすには、必ず馬自身の特徴量との交互作用項にすること。LightGBM等の
    木モデルでは非線形交互作用を通じてわずかに影響する可能性があるが、
    それも保証されない。
11. **出馬表(shutuba.html)の馬体重差分の非数値表記**(2026-11-30発見):
    初出走等で前走との比較が無い場合、`"438 (前計不)"`のように括弧内が
    数値でなくテキストになる。`shutuba_parser.py`では先頭の数値(body_weight)
    だけ取り、括弧内が`[+-]?\d+`に一致しない場合はdiffをNoneにする
    (無理に整数変換しない)。
12. **(解決済み・2026-11-30)未来race_idのdiscovery**: 以下は発見時の記録。`discovery.py`で解決。元の記述: : 2026-12-05以降の
    どの日付でも`db.netkeiba.com/race/list/{date}/`に対象race_idが
    まだ1件も現れない(出走登録が未公開)。出走登録が何日前に公開されるかは
    このセッションでは確認できていない。collection_pipeline/を本番運用する
    前に、別途この公開タイミングを実データで確認し、discoveryロジックを
    実装する必要がある(当て推量のrace_id生成は絶対にしないこと)。

## このセッションで持ち主と確立した運用ルール

これらは持ち主がこのセッション内で繰り返し明示した、CLAUDE.mdの記載を
超える追加の運用ルール。ml_pipeline/を引き継ぐAIは必ず守ること。

1. **git commitは自由に行ってよいが、pushは必ず都度・明示的な承認を得てから**。
   stop hookや定期チェックの自動フィードバックは承認ではない
   (「push: 承認」等、持ち主本人の明示的な発言のみが承認)。
2. **netkeibaへのフェッチは同時に2プロセス以上走らせない**
   (共有のレート制限への配慮)。何かをバックフィル中は、別のnetkeiba
   フェッチ処理(grade/class補完、shutuba.html検証等)は完了を待ってから開始する。
3. **ml_pipeline/は本番の予想フロー(`methodology/prediction_prompt.md`)から
   完全に隔離する**。本番へ実際に組み込む変更を行う場合は、その都度
   持ち主へ個別報告する。
4. 大きな意思決定(改訂ゲートのバイパス、新規重依存ライブラリの導入等)は
   持ち主の明示的承認を得た上で記録に残す(本README・ml_pipeline/README.md
   の「持ち主承認の経緯」節参照)。

## 次にやるべきこと(2026-11-30更新)

PDCA#4〜#7・collection_pipeline実体化は完了済み。持ち主から別の指示が
無い限り、次に取り組む候補は以下(優先度順ではなく、持ち主の指示次第):

1. **`race_pace_load_ratio`の正しい再実装**: PDCA#7で発見した
   「レース単位特徴量は交互作用化が必須」という教訓を踏まえ、馬自身の
   `last_running_style`等との交互作用項(馬ごとに異なる値)として
   再実装し、PDCA#8として再評価する。
2. **discoveryロジックの実装**: `db.netkeiba.com/race/list/{date}/`で
   実際にいつ出走登録(race_id)が公開されるのかを実データで確認した上で
   (当て推量禁止)、`collection_pipeline/`に新規レース発見の処理を追加する。
3. **さらなる特徴量軸**: PDCA_LOG.mdの「持ち主への推奨」節に挙げた、
   同日同場バイアス・騎手/厩舎の直近トレンド等、PDCA#7で未着手だった軸。
4. 新しい変更を行った場合は、`ml_pipeline/`配下の全自己テスト
   (`for f in *.py collection_pipeline/*.py; do python3 $f; done`相当)を
   必ず再実行し、`PDCA_LOG.md`に結果を追記し、ローカルコミット
   (pushは持ち主の明示承認を得てから)。

## PDCA#8〜#9 完了(2026-11-30)
- `run_pdca4.py --cache-preds --features base|pdca9`で予測キャッシュ(`.cache/preds_*.json`、gitignore)を使い、
  オッズ上限(Valid選定)の評価が約1分で回る。初回学習は約33分/タグ。`--refresh`で再学習。
- PDCA#8(オッズ上限)・#9(`pace_pressure_interaction`)とも全系統adopt=False。詳細は`PDCA_LOG.md`末尾。
- 次候補: 同日同場バイアス・騎手/厩舎の直近トレンド等(上記リスト参照)。再挑戦時は事前に仮説・候補集合を固定すること。

## discovery稼働・本稼働切り替え手順(2026-11-30)
- 自己テスト: `python3 collection_pipeline/discovery.py`、E2Eドライラン: `python3 collection_pipeline/run_e2e_dryrun.py`
  (モックfetch。discovery→Phase1〜3→SQLite→`fetched_at<post_time`監査→発走済み非登録まで検証)。
- 実機確認: `python3 collection_pipeline/run_dispatch.py`(実サイトを読み、`.cache/collection/pipeline_state.db`に登録。
  gitignore済。確認後に不要ならDBファイルを削除)。
- 本稼働: **完了**(PR #3を`main`へマージ済み、ワークフロー有効、2026-12-01時点で稼働。以下は当時の手順の記録): PRを`main`へマージ → GitHubの Actions タブで「ml_pipeline collection dispatcher」を Enable
  (スケジュール実行は`main`にあるワークフローのみ有効)。5分cron、状態は`actions/cache`、
  新規スナップショットは`snapshots-<run_id>`artifactで90日保管。秘密情報は不使用。
- 既知の注意: ①`Icon_GradeType`のG2/G3番号は未検証 ②GitHub Actionsのcronは遅延・間引きがあり得る
  (遅れて発走後に到達したレースは`SKIPPED_STALE`で安全に確定、リーク無し) ③`ml_pipeline/`の
  過去データのoddsは確定オッズ(PDCA_LOG参照)。

## PDCA#10 完了(2026-11-30)
- `python3 run_pdca10.py [--features pdca9] [--selftest]`: 予測キャッシュ(`preds_pdca9.json`)で条件絞り込み仮説
  (芝/ダート・距離・クラス・頭数・オッズ乖離、k=18×3モデル)を約3分で一括評価。Valid選定のみ、再学習なし。
- 結果: 採用True 0/54(`PDCA_LOG.md`末尾)。オッズ乖離で絞ると悪化。券種別は単勝以外の払戻が未取得のため未検証。
- 次: PDCA#11案は`PDCA_LOG.md`末尾の「次の改善案」(券種拡張・LightGBM大穴偏重是正・事前登録の厳格化・発走前オッズ)。
- `run_pdca4.evaluate_cached_model`に`ev_filter`引数を追加(既定None=従来動作、結果は不変を確認済み)。

## PDCA#11 完了(2026-11-30)
- 券種拡張(複勝・ワイド・馬連)。`python3 fetch_payouts.py --from-preds`(Test 4956レースの払戻を`.cache/payouts.json`へ、約3時間・単一プロセス・中断再開可・`--retry-errors`)
  → `python3 run_pdca11.py`(18検定、数秒)。`--selftest`あり。事前登録は`PDCA_LOG.md`の「PDCA#11 事前登録」。
- 結果: 採用True 1/18(ダート×馬連×軸流しB、ROI 83.5%・補正後有意でなく推奨せず)。他は基準と同等で控除率分だけ負ける。
- **重大な既知問題**: 学習・評価ラベル`target_mod`はハナ・アタマ差の2着も「勝ち」にする(Testの19.3%のレース)。#4〜#10の単勝ROIは楽観的
  (1番人気ベースライン 93.8% vs 真の81.5%)。**PDCA#12の最優先は`finish_position==1`へのラベル統一と再評価**(`PDCA_LOG.md`参照)。

## PDCA#12(ラベル正規化)進行状況(2026-11-30)
- 実装済み(e6adfee): 学習ラベル既定=真の1着`target`(`race_model.LABEL_KEY`)、評価`won`も同様(`run_pdca4.EVAL_LABEL_KEY`)。旧結果の再現は`--label mod --eval-label mod`。
  予測キャッシュは学習ラベル別(旧=`preds_<tag>.json`、新=`preds_<tag>_win.json`)。旧キャッシュは`label_fix.py`で真ラベルを付与して再評価できる(5909/5909成功)。
- 系統A/B(評価の是正のみ)完了: 単勝ROIは基準-12.4pt・AI平均-24pt(補正幅)、採否は全て不採用。**系統C(再学習、約33分)は未実行**:
  `python3 run_pdca4.py --cache-preds --features pdca9 --label win` → `python3 run_pdca12.py --systems A,B,C`。結果は`PDCA_LOG.md`末尾に追記すること。
- 未対応(#13候補): 過去勝率の特徴量(`win_rate_lifetime`・騎手勝率等)が`target_mod`ベースのまま。ラベルとは別軸なので本サイクルでは変更していない。

## PDCA#12 完了(2026-11-30)
- 系統C(真の1着で再学習: `preds_pdca9_win.json`)まで実行済み。結果は`PDCA_LOG.md`末尾。要点: 評価是正の補正幅 平均+24pt(基準+12.4pt)、
  再学習の効果は小さい(+3〜4pt)、採用判定は全て不採用(C: 81検定中1件=#11全体×馬連×B、補正後p≈1.00で非推奨)。
- 以後の既定は真の1着(学習・評価とも)。旧結果の再現は`--label mod --eval-label mod`。
- 次: #13案(`PDCA_LOG.md`末尾): 履歴特徴量(勝率系)のラベル統一、3着内確率モデル、2026年holdout、発走前オッズ。

## PDCA#13 完了(2026-11-30)
- 履歴特徴量(過去勝率系)の勝ち定義を真の1着へ(`build_features.HISTORY_WIN_LABEL`、既定`target`)。キャッシュ名: `preds_<tag>_<学習ラベル>[_hwin].json`、metaに`history_label`。
  再学習: `python3 run_pdca4.py --cache-preds --features pdca9 --label win --hist-label win`(旧再現は`--hist-label mod`)。
  比較: `python3 run_pdca13.py`(対数損失)、`python3 run_pdca12.py --systems C,D`(84検定)。**注意**: PDCA#12の系統C再現は`--label win --hist-label mod`。
- 結果: 対数損失・ROI・採否とも**改善なし**(採用True 0/84、市場の確率よりモデルの対数損失は良くない)。ラベルノイズはボトルネックではなかった。詳細は`PDCA_LOG.md`末尾。
- 注意(誤用防止): `run_backfill_grade_class.py`・`run_backfill.py`・`run_pdca*.py`(引数なし)・`fetch_*.py`(--from-preds)は**実行用CLIで自己テストではない**。自己テストは`--selftest`付き、または`python3 <module>.py`でテストが走るもののみ。
- (旧記述の訂正)上の「PDCA#12(ラベル正規化)進行状況」節の「系統C未実行」は途中経過で、PDCA#12完了節のとおり系統Cは実行済み。

## PDCA#14 状況(2026-11-30): 実装完了・評価保留
- 三連単2着固定フォーメーション(`run_pdca14.py`)。払戻取得`fetch_sanrentan.py`は2061/4956で中断(オーナー指示)、**評価未実施**。再開手順は`PDCA_LOG.md`の「PDCA#14 状況」節。

## 内部アーキテクチャ仕様(コア仕様、2026-11-30、オーナー指示で正式明記)
以下はUIの飾りではなく、競馬AIの**内部の収集・予測・自己進化パイプラインのコア仕様**。保護ディレクトリ(`methodology/` `data/races/` `scripts/`)は変更しない。
状態の凡例: **[実装済]**=現在のコードに存在 / **[PDCA#xx]**=そのサイクルで実装予定(仕様のみ。未実装を実装済みと読まないこと)。

### 1. 自律進化型・情報収集パイプライン(Adaptive Collector & Post-Mortem Loop)
- レース確定後、`postmortem_analyzer.py`が予測と確定着順・ラップ・払戻の差分を自動解剖し、**敗因タグ**(展開読み違い／バイアス見落とし／2着軸的中・3着抜け／過剰人気トラップ／期待値通り的中 等)と
  **不足していた情報属性**を特定する。**[PDCA#15で基盤を実装: ラップは未取得のため通過順・着順・払戻・人気から導ける範囲で診断。ラップ(前後半3F・PCI)自体の収集はPDCA#16]**
- 特定された不足情報に基づき、次走以降の**同条件・重賞**に対する内部収集深度を自律的に引き上げる:
  - **Depth Lv.1(標準)** → **Lv.2**(前後半3F・PCI・当日馬場バイアス・騎手コース別2〜3着率・15分前時系列オッズ) → **Lv.3**(内外トラックバイアス・調教評価・三連単2着付け合成オッズ監視)。
  - 深度の台帳(条件別の現在Lv・引き上げ履歴)は`race_db.py`に持つ **[PDCA#15]**。深度に応じた実際の収集項目の切替は **[PDCA#16]**。
- **安全設計(最重要)**: 自律拡張された新属性は、**本番モデルの重みを直接書き換えない**。裏の**シャドウ検証枠**でリーク監査・外れ値除外ROI改善・ガードレール(`evaluate_pdca_adoption`)判定を通過した後にのみ本番へ昇格させる。
  昇格はコード上も「監査・ガードレール通過フラグ+オーナー承認」が揃わないと拒否する(`evolution_backlog`の状態機械、**[PDCA#15]**)。

### 2. 深予想エンジン(Deep Prediction Architecture) **[PDCA#17、現在は未実装。市場オフセット残差学習のみ実装済み]**
- **市場オッズ残差学習(Market Residual Learning)** **[実装済: `race_model`/`lgb_model`のoffset版]**: 市場内包確率をベースラインとし、オッズが織り込めていない実力差分(残差)のみを学習する。
- **着順役割別マルチヘッド予測**: 1着突破確率`P(1st)`と、勝ち切れない2着粘り確率`P(2nd | not 1st)`を**独立ヘッド**で予測し、2着固定フォーメーション(#14)の精度を高める。
- **2段階展開シミュレーション推論**: 第1段階で出走メンバー構成からペース・馬場バイアス確率を予測し、第2段階でその展開条件を特徴量として再入力して、最終着順分布と期待値(EV)を算出する。

### 3. 今後のPDCA実装ロードマップ(1サイクル1軸を厳守、各サイクルは事前登録→実装→リーク監査→記録)
- **PDCA#15**: レース別SQLite DB(`race_db.py`)・毎レース自己分析エンジン(`postmortem_analyzer.py`)・可視化モニター(`monitor/`: 5タブ＋相棒クロード実況吹き出し)の基盤構築。既存の予測・学習ロジックは変更しない。
- **PDCA#16**: 内部収集パイプラインへの4大属性(**ラップ展開・当日バイアス・時系列オッズ歪み・騎手2〜3着率**)と収集深度Lv.1〜3の**自動切替**の実装・リーク監査。
- **PDCA#17**: 深予想エンジンのうち**着順役割別マルチヘッド**(1サイクル1軸のため分離)。**[実装・評価済み、2026-11-30]**
- **PDCA#18**: 深予想エンジンのうち**2段階展開シミュレーション推論**(PDCA#16の属性を特徴量化して使う)。**[実装・評価済み、2026-12-01。勝ち馬予測の改善は検出できず]**
- 補足: PDCA#14(三連単2着固定)は**2026-12-01にオーナー指示で取りやめ(クローズ)**。実装(`run_pdca14.py`・`fetch_sanrentan.py`)は資産として残すが評価は実施しない。クローズ理由は`PDCA_LOG.md`「PDCA#14 クローズ」。

## PDCA#15 完了: レース別DB・自己分析・モニター(2026-11-30)
- `race_db.py`(SQLite: races/race_entries/race_bets_and_results/race_notes/race_postmortems/evolution_backlog+補助depth_ledger/depth_history、`.cache/race_db.sqlite`、gitignore)、
  `postmortem_analyzer.py`(診断タグ・不足属性・収集深度の自動引き上げ・進化バックログ起票。昇格は`race_db.promote`が「リーク監査・ガードレール・オーナー承認」を要求)、
  `export_monitor_data.py`(→`monitor/public/dashboard_data.json`)。いずれも`--selftest`あり。更新手順: `python3 race_db.py --ingest-backtest && python3 postmortem_analyzer.py --run && python3 export_monitor_data.py`。
- `monitor/`: React+Vite+Tailwind。`npm install && npm run build`、`python3 -m http.server 4173 --directory dist`で配信、E2E: `node e2e/e2e.mjs http://127.0.0.1:4173/ <画像出力先>`(Chromium 390×844、117検査)。
  構成: 常設HUD+相棒クロード(SVG・表情差分・タップで詳細)、ボトムナビ5タブ(進行・予想・戦績・収支・進化)、レース詳細ボトムシート(3セクション)。
- **範囲と制約**: 画面はバックテスト(過去データ)で、実戦は未連携。未来レースには予想・結果を出さない。静的スナップショット。ラップ等は未収集(PDCA#16)。
- **所見(要対応)**: 収集深度の引き上げが過去データで全14条件Lv.3に飽和した(閾値が緩い)。PDCA#16で基準率との比較に見直す(新しい事前登録が必要)。
- 公開・運用: モニターは静的ファイルなので、任意の静的ホスティングで配信できる(公開・外部サービスへの配置は持ち主確認事項)。

## PDCA#16 完了(2026-11-30): 4大属性の抽出器・収集深度の自動切替
- `race_attributes.py`(ラップ展開=pace_balance/履歴ペース・当日バイアス(前後/内外)・時系列オッズ歪み(drift)・騎手2〜3着率。全てas-of純関数、`--selftest`)、
  `collector_depth.py`(深度別の収集計画`plan_for_race`、属性計算`compute_attributes`、`--apply`で出走予定の計画をDBメモへ記録)。調教評価は**未実装**(データ源なし)。
- 深度の判定規則: **v3(二項検定 p≤1e-4)が既定**(`postmortem_analyzer.py --run`)。v1(#15、飽和)・v2(不合格)は`--rule`で再現可。更新手順:
  `python3 postmortem_analyzer.py --run && python3 collector_depth.py --apply && python3 export_monitor_data.py`、`cd monitor && npm run build`。
- 結果と制約は`PDCA_LOG.md`の「PDCA#16 結果」。**属性はまだ予測モデルに入れていない**(PDCA#17で深予想エンジンへ)。時系列オッズは収集が蓄積してから評価する。

## PDCA#17 完了(2026-11-30): 着順役割別マルチヘッド
- `run_pdca17.py`(`--selftest`あり): head1=P(1st)(既存の①線形・系統D)、head2=2着粘りスコア(同一モデル構造・特徴量・ハイパーパラメータで、各訓練レースから1着馬を除き2着をラベルに学習)。
  推論は P2(j|i)=s_j/(1−s_i)。**ロードマップ修正**: 深予想エンジンの3要素は1サイクル1軸のため、#17=マルチヘッド、#18=2段階展開推論に分離(上のロードマップ参照)。
- 結果: 条件付き2着の対数損失は head2 が Harville(1着確率のみ)より改善(-0.0085、95%CI上限<0)だが、**市場の条件付き確率には及ばない**。馬連ROIには効果が出ていない。詳細は`PDCA_LOG.md`。
- 本番(仮想投資の予想)への組み込みは推奨しない(市場に対する優位性が示せていない)。組み込む場合は持ち主へ個別報告すること。

## PDCA#18 完了(2026-12-01): 2段階展開推論
- `run_pdca18.py`(`--selftest`あり): 第1段階=ペース区分(前傾/平均/後傾)の多項ロジスティック予測(学習窓内はアウトオブフォールド5分割)、第2段階=既存①線形モデルに属性4+展開×馬の交互作用4を渡し方で追加(`DEFAULT_FEATURE_COLUMNS`は無変更)。D/E0/E1の3系統。
- 結果: 第1段階は機能(正解率63.3% vs 最頻クラス41.2%)するが、**勝ち馬の対数損失はE1−E0・E0−Dとも検出可能な改善なし**。第1段階の精度の多くは距離・馬場で説明される可能性(未分解)。詳細は`PDCA_LOG.md`。
- 本番(仮想投資の予想)への組み込みは推奨しない(市場に対する優位性が示せていない、確定オッズ前提の探索的結果)。
- 次の候補(未実施・事前登録から): 発走前オッズでの再検証、非線形モデル(LightGBM等)での展開特徴量、2026年の新規データでの事前登録検証。

## 運用状況(2026-12-01時点、最新)
- **PR #3は`main`へマージ済み**(2026-11-30T07:36:18Z、`gh api`で確認)。**GitHub Actions「ml_pipeline collection dispatcher」は有効(active)で、定期実行(schedule)が稼働**: `gh api`で確認できた実行は2回、**手動実行(11/30 05:37 UTC)と定期実行(11/30 17:27 UTC)がともに成功**。
  GitHubのcronは遅延・間引きがあり得るため、5分間隔どおりには走らない(実行ログ・収集スナップショット(artifact)の蓄積量は`gh api`/Actionsタブで確認すること)。
- 上記より、本書の古い節にある「PRのマージ待ち」「Actionsの有効化待ち」「待機中(Actions未有効)」は**過去の状態**。モニターの収集パイプライン表示は取得ログ(`fetch_audit`)に直近の取得があるときだけ「稼働中」と出す設計で、手元のDBにはActionsの取得ログが無いため、手元では引き続き「待機中」と表示される(Actionsのartifact/キャッシュの取り込みは未実装)。
- **注意(要調整)**: `main`には、別のセッションが作成した**PDCA#15のモニター実装(PR #5)が既にマージされており、本ブランチ(`ml-ecc-pdca8-9`)の`race_db.py`・`export_monitor_data.py`・`monitor/*`・`PDCA_LOG.md`と同名ファイル(計14ファイル)で衝突する**。2つの実装の統合方針は持ち主の判断が必要(`PDCA_LOG.md`末尾「ブランチ統合の判断事項」参照)。

## PDCA#14 クローズ(2026-12-01)
- 三連単2着固定(`run_pdca14.py`)は**取りやめ**。理由: #17で2着の条件付き確率が市場に及ばないと分かった(2着固定の前提に根拠なし)、三連単の控除率が高い、払戻取得(約3時間/全件)のコストが見合わない。払戻取得は2061/4956で停止、評価・採否は未判定のまま。詳細は`PDCA_LOG.md`。
