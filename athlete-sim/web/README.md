# athlete-sim web

アスリート育成シミュレーション（[../README.md](../README.md) / [../HANDOVER.md](../HANDOVER.md) 参照）の
スマホ最適化Webアプリ（React + Vite + TypeScript）。

## セットアップ・実行

```bash
npm install
npm run dev              # 開発サーバ
npm run build            # 本番ビルド(dist/)。アセット参照は相対パス(base: "./")になっている
npm run preview          # ビルド結果をローカルで確認
npm run e2e              # ビルド＋Playwright結合テスト
```

## 静的ホスティング・GitHub Pagesでの公開

`vite.config.ts`で`base: "./"`を設定しているため、`npm run build`で生成される`dist/`は
ルート(`/`)以外の任意のサブパス（GitHub Pagesのプロジェクトページ等）や、
`dist/`フォルダをそのままコピーした単一フォルダ配信でもアセット参照が壊れずに動作する。
URLルーティングを使わないシングルページ構成のため、GitHub Pages特有の
「存在しないパス直アクセスで404になる」問題も発生しない。

### GitHub Pagesに公開する手順

1. `./scripts/publish-gh-pages.sh` を実行する（ビルド→`gh-pages`ブランチへのpushまでを行う。
   `origin`へのpush権限が必要）。
2. リポジトリの **Settings → Pages** で、Source を「Deploy from a branch」、
   ブランチを **`gh-pages`** （フォルダは `/`）に設定する（この設定変更は持ち主の操作が必要）。
3. 数分後、`https://<ユーザー名>.github.io/<リポジトリ名>/` で公開される。

内容を更新したい場合は、変更をコミットしたうえで再度 `./scripts/publish-gh-pages.sh` を実行する。
