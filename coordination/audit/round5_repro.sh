#!/usr/bin/env bash
# 第5ラウンドの監査用: 完全 checkout（指定 SHA）→ 全 selftest 再実行 → 結果を1ファイルに固定する。
# 使い方: bash coordination/audit/round5_repro.sh <git-sha> <out-file>
set -u
SHA="${1:?sha}"; OUT="${2:?out}"
TMP="$(mktemp -d)"
git clone -q https://github.com/RYOkeiba/keiba.git "$TMP/keiba" && cd "$TMP/keiba" && git checkout -q "$SHA" || { echo "checkout failed" > "$OUT"; exit 1; }
{
  echo "head=$(git rev-parse HEAD)"
  echo "python=$(python3 --version 2>&1)"
  for t in ml_pipeline/alpha_factory/guillotine.py ml_pipeline/t001_contract.py ml_pipeline/isolated_predictor.py ml_pipeline/backtest_batch.py; do
    if [ "$t" = ml_pipeline/isolated_predictor.py ] || [ "$t" = ml_pipeline/backtest_batch.py ]; then
      timeout 900 sudo -E env PATH="$PATH" python3 "$t" --selftest > "$TMP/$(basename $t).log" 2>&1; rc=$?
    else
      timeout 900 python3 "$t" --selftest > "$TMP/$(basename $t).log" 2>&1; rc=$?
    fi
    echo "selftest $t rc=$rc"
    grep -E "EVIDENCE|自己テストOK|PASS" "$TMP/$(basename $t).log" | sed 's/^/  /'
  done
  echo "frozen_paths_diff_lines=$(git diff --stat "$(git rev-list --max-parents=0 HEAD | tail -1)" -- methodology/ data/races/ scripts/ 2>/dev/null | wc -l)"
} > "$OUT" 2>&1
cat "$OUT"
