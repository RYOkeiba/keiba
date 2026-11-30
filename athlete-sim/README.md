# athlete-sim

スポーツ科学・運動生理学に基づく「アスリート／ファイター育成シミュレーション」。
**既存の競馬予想本番システム（`methodology/` `data/races/` `scripts/` `ml_pipeline/`）とは
完全に無関係な別プロジェクト**として、このディレクトリ内に分離して開発している。
詳細な経緯・設計方針は [HANDOVER.md](HANDOVER.md)、各PDCAサイクルの検証結果は
[PDCA_LOG.md](PDCA_LOG.md) を参照。

PDCA#1〜#3完了。計算エンジン・試合シミュレーター・バイト/ショップ経済ループ・セーブロード・
スマホ最適化Webアプリまで一通り動く。

## セットアップ・実行

### 計算エンジン(`src/`)

```bash
cd athlete-sim
npm install
npm run build          # tsc によるビルド
npm run verify          # ビルド＋科学的・経済的妥当性の自動検証(PDCA#1/#2、計14項目)を実行
```

### Webアプリ(`web/`)

```bash
cd athlete-sim/web
npm install
npm run dev             # 開発サーバ
npm run build           # 本番ビルド(tsc -b && vite build)
npm run e2e             # ビルド＋Playwrightによる結合テスト
```

## ディレクトリ

```
data/        種目・サプリ・バイト・競技・アップグレードのJSONマスタ
src/         計算エンジン・経済ロジック本体（TypeScript、Node向け）
             data.browser.ts はブラウザ(Vite)向けの差し替え実装
verify/      科学的・経済的妥当性の自動検証スクリプト(Node実行)
web/         スマホ最適化Webアプリ(React + Vite + TypeScript)
  e2e/       Playwrightによる結合テスト
```
