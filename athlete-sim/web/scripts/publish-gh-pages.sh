#!/usr/bin/env bash
# athlete-sim/web を GitHub Pages 用の gh-pages ブランチへ公開するためのスクリプト(PDCA#4)。
#
# このスクリプト自体はリポジトリの Settings→Pages を変更しない(持ち主の操作が必要)。
# gh-pages ブランチへ dist/ の内容をpushするところまでを行う。
#
# 使い方:
#   cd athlete-sim/web
#   ./scripts/publish-gh-pages.sh
#
# 前提: リモート "origin" へのpush権限があること。
set -euo pipefail

WEB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# gitリポジトリのルートを相対パスの深さ決め打ちではなく実際の.gitから検出する
# (athlete-simがネストしたリポジトリでも、web/がルート直下のリポジトリでも動く)
REPO_ROOT="$(git -C "${WEB_DIR}" rev-parse --show-toplevel)"
WORKTREE_DIR="$(mktemp -d)"

echo "==> ビルド(${WEB_DIR})"
cd "${WEB_DIR}"
npm run build

echo "==> gh-pages ブランチ用のworktreeを作成: ${WORKTREE_DIR}"
cd "${REPO_ROOT}"
# shallow clone(--depth 1)ではfetchの既定refspecがmainしか追跡しないことがあるため、
# refs/remotes/origin/gh-pagesの有無ではなくFETCH_HEADを直接使って既存ブランチの有無を判定する
# (これによりoriginのgh-pagesを正しい親として積み重ね、非fast-forward pushを防ぐ)。
if git fetch origin gh-pages 2>/dev/null; then
  git worktree add -B gh-pages "${WORKTREE_DIR}" FETCH_HEAD
else
  git worktree add --detach "${WORKTREE_DIR}"
  (cd "${WORKTREE_DIR}" && git checkout --orphan gh-pages && git rm -rf . > /dev/null)
fi

echo "==> dist/ の内容をworktreeへコピー"
find "${WORKTREE_DIR}" -mindepth 1 -maxdepth 1 ! -name '.git' -exec rm -rf {} +
cp -r "${WEB_DIR}/dist/." "${WORKTREE_DIR}/"
touch "${WORKTREE_DIR}/.nojekyll"

echo "==> commit & push"
cd "${WORKTREE_DIR}"
git add -A
if git diff --cached --quiet; then
  echo "変更なし。公開内容は最新のままです。"
else
  git commit -m "athlete-sim web: publish build to gh-pages"
  git push origin gh-pages
fi

cd "${REPO_ROOT}"
git worktree remove "${WORKTREE_DIR}" --force

echo "==> 完了。リポジトリの Settings > Pages で、Source を 'gh-pages' ブランチに設定すると公開されます。"
