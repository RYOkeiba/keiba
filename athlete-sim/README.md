# athlete-sim

スポーツ科学・運動生理学に基づく「アスリート／ファイター育成シミュレーション」。
**既存の競馬予想本番システム（`methodology/` `data/races/` `scripts/` `ml_pipeline/`）とは
完全に無関係な別プロジェクト**として、このディレクトリ内に分離して開発している。
詳細な経緯・設計方針は [HANDOVER.md](HANDOVER.md)、各PDCAサイクルの検証結果は
[PDCA_LOG.md](PDCA_LOG.md) を参照。

現状（PDCA#1完了時点）は計算エンジンのみで、UI・試合シミュレーター・経済システムは未実装。

## セットアップ・実行

```bash
cd athlete-sim
npm install
npm run build     # tsc によるビルド
npm run verify     # ビルド＋4シナリオの科学的妥当性検証を実行
```

## ディレクトリ

```
data/        種目・サプリのJSONマスタ
src/         計算エンジン本体（TypeScript）
verify/      科学的妥当性の自動検証スクリプト
```
