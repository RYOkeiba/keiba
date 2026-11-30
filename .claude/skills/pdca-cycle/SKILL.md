---
name: pdca-cycle
description: ml_pipeline の検証ループ手順。キャッシュ済み予測の再利用、Valid側探索、Test評価、PDCA_LOG記録、leak-reviewer監査までを定型化する。
---

# PDCAサイクル手順

前提: `ml_pipeline/` で作業し、本番系（methodology/ data/races/ scripts/）は触らない。

1. **仮説と変更点を1行で決める**（変更は1サイクル1軸。複数同時変更は効果を分離できない）。
2. **予測キャッシュを使う**: モデル/特徴量が変わらない評価変更（賭け方・フィルタ）は `python3 run_pdca4.py --cache-preds` で `.cache/` のTest予測を再利用し再学習しない。特徴量/モデルを変えたらキャッシュを更新（再学習）する。
3. **Valid側でグリッド探索**: shrinkage・EV閾値・オッズ上限などの選定は各ウィンドウのTrain内側スライス（時系列末尾）だけで行う。Testは見ない。
4. **Test評価**: 選定済み条件を固定してTestへ適用し、全レース版とG3以上版の ROI / 外れ値除外ROI / STD比 / 95%CI / 較正誤差 / シャープ / 採用判定 を表にする。ガードレールは変更しない。
5. **記録**: `ml_pipeline/PDCA_LOG.md` に仮説・変更・結果表・結論・教訓を追記する（探索的か確証的かを明記）。
6. **監査**: `leak-reviewer` エージェントで監査し、NGを修正する。
7. **検証**: 全自己テスト（`for f in *.py collection_pipeline/*.py; do python3 $f; done`）と `git diff --stat` を確認し、ローカルcommit。pushは承認待ち。
