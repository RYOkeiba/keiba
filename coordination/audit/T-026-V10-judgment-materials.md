# T-026 V10 ゲート判定の材料（2026-12-02、Claude Code 作成。判定は独立監査（ChatGPT）が行う）
発注: 参謀が 2026-12-03 01:05 以降（ChatGPT 上限リセット後）に発注。

## 1. 対象
- 修正 commit: `eaace59f25bfa0246e9149e4b1a5a308ebce515f`（ブランチ `cc-v10fix`）。
- V10 の指摘（coordination/audit/T-026-r10.md）: Lockbox 開始日が固定仕様 SHA の対象外で、同一 SHA・同一入力・同一仮説でも開始日引数により結果が変わる。文字列 `'false'` を真として扱う。
- 再現スクリプト: `coordination/audit/T-026-r10-probe-lockbox.py`（cx-r10-lockbox-recheck ブランチ）。

## 2. 差分の要約（V10 修正のみ）
- 対象ファイル: `ml_pipeline/backtest_batch.py`（+30/-13）、`ml_pipeline/isolated_predictor.py`（呼び出しの引数追加）。
- 修正 1（Lockbox 境界の仕様固定）: `frozen_split_spec(..., lockbox_start=...)` を追加し、仕様（SHA）に `lockbox_start` を含める。`evaluate_batch` は、仕様の境界が無い場合と、引数の境界と仕様が一致しない場合に、採点前に `ValueError` で拒否する。
- 修正 2（bool 型の強制）: `allow_post_time_as_result_proxy` は `bool` 型のみ。文字列は `TypeError`。
- テスト変更の内訳（期待値の緩和ではない）:
  - 仕様作成の呼び出しに `lockbox_start="2099-01-01"` を追加（入力の追加のみ）。
  - Lockbox 窓の検査テストは、境界 `2023-06-01` の仕様（`spec_lb`）に切り替え。期待例外（LeakError）は不変。
  - 追加: 境界不一致（ValueError）、bool 型（TypeError）の回帰テスト。
- 凍結パス（methodology/ data/races/ scripts/）の差分: 0。

## 3. 検証の結果（再現可能なもの）
- 自己テスト: `python3 ml_pipeline/backtest_batch.py --selftest` PASS（cc-v10fix 上で確認）。
- 再現スクリプトの挙動: 文字列 `'false'` は TypeError で拒否（従来は真扱い）。境界不一致は採点前に ValueError。

## 4. 独立監査での観点（判定の条件）
1. 境界の照合が採点前に働くこと（ledger への書込みの前か）。台帳の failed 記録の扱い。
2. 境界の値（2099-01-01 等）は、テスト用のダミーであり、本番の Lockbox 境界ではない。本番の境界は 2026-12-06 以降（completion-criteria.md 追記、持ち主決定 2026-12-02 23:35）。この境界の固定方法（仕様への明示）が、本番の評価で実際に使われることの確認。
3. 残件（V10 の監査メモより）: 多重比較の holm は記録のみ（補正の適用は確証の段階で要確認）、型不正の網羅（時刻設定の型）、OS 隔離の独立検証。
4. 既知の注意: `cc-v10fix` は PR #83 の鎖（main より古い基点）上にあるため、main との差分は大きく見える（40 files）。V10 の修正差分は上記の 2 ファイルのみ。
5. 仮説の採否判定には、ゲート合格まで使わない（従来どおり）。

## 5. ゲートの判定に必要な残り（現状）
- Holm の確定: 反映済み（2026-12-02 持ち主決定）。
- Lockbox 境界: 固定済み（2026-12-06 以降）。
- 残るブロッカーは「cc-v10fix の独立再監査」の 1 点。
