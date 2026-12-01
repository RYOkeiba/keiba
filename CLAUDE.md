# CLAUDE.md

このリポジトリを開くすべてのセッションが最初に読むべき、常時有効なルール。
詳細はここから各ファイルへ飛ぶこと。

## これは何か
JRA平地重賞（G3以上）の予想を自動で回す**仮想投資**システム。実際の馬券は買わない。
判定日2027-04-30、AI回収率が1番人気単勝を上回るかを検証する。
詳細: [handover/README.md](handover/README.md) → [handover/ALL.md](handover/ALL.md)

**2026-10-26、クラウド本番切替・旧サーバー解約が完了し、このクラウド環境が唯一の
本番運用系になった**（予定11/9・11/10-16より前倒し、持ち主確認済み）。サーバー版
（競馬課長・旧部長・株課長の各セッション）は消滅済み。並走期間(10/31-11/1, 11/7-8)
によるサーバー版との比較検証は省略された（handover/approval_gates.md #3参照）。

## 絶対のルール（例外なし）
- 馬券は買わない（仮想のお金のみ）。株の注文も出さない。
- 秘密（webhook URL・パスワード・APIキー等）は**表示しない・コミットしない**。
  過去に一度、webhook値が会話に露出した実例がある（handover/ALL.md §5参照）。
- お金・本番切替・再起動・sudo・課金・秘密・ルール変更・cron停止・解約は**持ち主確認必須**。
- 発走済みレースへの事後的な「予想」は作らない（情報リーク防止、
  methodology/verification_design.md）。
- 数値（回収率・期待値・確率）はClaudeが暗算せず、`scripts/`のPythonコードの出力を正とする。

## ディレクトリ構成
```
handover/      申し送り・組織・承認ゲート（持ち主確認が要る項目の一覧）
methodology/   予想の仕様書（何を集めるか・どう判断するか・どう検証するか）
data/races/    レースごとの記録（collection.md・prediction.mdともに永続保存、削除しない。
               2026-10-25改訂：再現性確保のため削除方針を撤回、持ち主確認済み）
data/stats/    統計の蓄積（永続）
data/backtest/ 過去検証
scripts/       実行ツール（数値計算はここが唯一の正）
keiba/         【2026-10-26時点で廃止】旧サーバー版の本番コード。サーバー解約により
               管理者（競馬課長）は消滅、現在は参照用の遺構。このクラウド環境が
               唯一の本番運用系（make_schedule.py等の既知の不備はcycle_audit.md参照）
```

## まず読むもの
1. [methodology/cycle_overview.md](methodology/cycle_overview.md) — サイクル全体の流れ
2. [methodology/collection_spec.md](methodology/collection_spec.md) — 何を集めるか（対象レース=G3以上）
3. [methodology/prediction_prompt.md](methodology/prediction_prompt.md) — どう予想するか
4. [handover/approval_gates.md](handover/approval_gates.md) — 持ち主確認が必要な項目一覧
5. [methodology/operational_practices.md](methodology/operational_practices.md) — Plan Mode・並列Subagentの使い方
6. [methodology/troubleshooting_faq.md](methodology/troubleshooting_faq.md) — よくある詰まり所のFAQ
7. [handover/audit_prompt.md](handover/audit_prompt.md) — 外部エンジニアAIに再評価させるためのプロンプト（改訂月に再利用）

## 検証コマンド
```bash
python3 scripts/race_data_audit.py <race_id>       # 収集前に必ず実行、異常なら止める
                                                     # 過去レースでの手順テスト/バックテストは
                                                     # --historicalを付ける（無いと古いオッズでFAILする）
python3 scripts/probability_model.py                # 自己テスト
python3 scripts/bet_value_analysis.py               # 自己テスト
python3 scripts/compute_backtest_stats.py            # 自己テスト
python3 scripts/monthly_review.py --selftest          # 自己テスト（月次振り返り）
python3 scripts/monthly_review.py                     # 今月分の振り返りを出力
python3 scripts/monthly_review.py --cumulative         # 累計（判定日2027-04-30の判断に使う）
python3 scripts/weekly_collection_report.py --selftest # 自己テスト（週末収集状況）
python3 scripts/weekly_collection_report.py            # 直近週末の収集状況をDiscord通知
python3 scripts/methodology_version.py                 # 予想時に記録する手法バージョン(gitハッシュ)を表示
```

## 運用上の教訓（繰り返さないこと）
- 構造化データの抽出はWebFetch（AI要約）に頼らず、`scripts/fetch_netkeiba.py` + BeautifulSoupで
  生HTMLを直接パースする（WebFetchの要約誤りを過去に検出、methodology/cycle_audit.md参照）。
- 「量を優先する」指示でも、対象レースを事前に一覧化してから処理する（処理漏れが過去に発生）。
- 手法変更は1・4・7・10月のみ、最大2箇所、結果10レース以上そろってから
  （methodology/README.mdの改訂ルール）。

## 同時編集プロトコル（2026-12-01追加）
このリポジトリは ChatGPT / Claude Code / Muse が同時並行で編集する。
作業前に必ず [AGENTS.md](AGENTS.md) を読み、その開始プロトコル（最新main取得・open PR/Issue確認・範囲宣言・担当プレフィックス）に従うこと。
「最新」の正は main のみ。状態ファイル（PDCA_LOG・AI_HANDOVER・LEARNING_LOG・experiments.jsonl）は末尾追記のみ。
