# operational_practices（Claude Codeの使い方そのものに関する運用ルール）

## 目次
1. [役割](#役割)
2. [Plan Modeの使用ルール](#plan-modeの使用ルール)
3. [並列Subagentの使用ルール](#並列subagentの使用ルール)
4. [適用ルール（重要）](#適用ルール重要)

## 役割
collection_spec.md・prediction_prompt.mdは「何を予想するか」のルール。
このファイルは「Claude Codeをどう動かすか」という、予想の中身ではない
運用面のルールを記録する（Claude Code & MCP活用レポートを参考に導入）。

## Plan Modeの使用ルール
- **手法変更（methodology/README.mdの改訂：1・4・7・10月、最大2箇所）を行う際は、
  直接collection_spec.md / prediction_prompt.mdを編集する前に、必ずPlan Mode
  （Shift+Tab）でまず計画だけを固める。**
  - 理由: 手法変更は影響範囲が広く、間違えると過去の検証（feedback_log.md・
    data/backtest/の蓄積）との整合性が崩れる。コードを書く／ファイルを編集する前に
    「変更点は何か・根拠データは何か・改訂ルールの条件（結果10レース以上等）を
    満たしているか」を計画段階で明示してから実行する。
  - 平常運用（通常のサイクル①〜⑥：収集・予想・結果照合・feedback記録）では
    Plan Modeは不要（確立済みの繰り返し作業のため）。

## 並列Subagentの使用ルール
- **同日に複数のG3以上のレースを処理する必要がある場合、レースごとに
  Subagent（Agent tool, subagent_type省略かgeneral-purpose）を並列起動し、
  各レースの収集→予想を独立に進めさせ、最後に結果をまとめて統合する。**
  - 理由: 逐次処理だと「回しまくる」指示の下で処理対象を見失い、処理漏れが
    起きた実例がある（cycle_audit.md 2026-10-25「全36レース処理完了」誤報告）。
    並列化自体は処理漏れを直接防がないため、**必ず対象レースの一覧化
    （チェックリスト化）を先に行ってから**並列Subagentに割り振る。
  - 1レースのみの処理では並列化不要（オーバーヘッドが増えるだけ）。
  - 各Subagentの出力（collection.md/prediction.md）は独立したファイルに
    書かせるため競合しない。Discord通知・feedback_log.mdへの記載は、
    全Subagent完了後に主軸（本セッション）が一括で行う（通知の重複防止）。

## 適用ルール（重要）
- この2ルールは「Claude Codeの動かし方」であり、collection_spec.md /
  prediction_prompt.mdの改訂ルール（1/4/7/10月・最大2箇所）の対象外。
  運用上の工夫として即時適用してよい。
- ただし予想ロジックそのもの（型1-6の判断基準）には一切影響させない。
  並列Subagentを使っても、各レースの予想プロセスは既存のprediction_prompt.md
  をそのまま適用する。
