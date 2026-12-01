# T-013 独立検証・敵対的レビュー

- 担当: ChatGPT WORK / 対象 main: `a3f7d2df899b53d819b30d038488e8f69016066c` / 確認日: 2026-12-01 JST
- 作業宣言: [Issue #35](https://github.com/RYOkeiba/keiba/issues/35) / claim: [PR #36](https://github.com/RYOkeiba/keiba/pull/36)
- 未完リストと計画: 収集停止の整合、Release→探索→Pages の証跡、異常時の表示を、順に Actions と合成ケースで照合する。判断や実データが必要な場合は未検証とする。

| 確認項目 | 結果 | 証跡 |
|---|---|---|
| 履歴構築が異常時にチェックポイントを残す | PASS。12月1日15:30 JST、2024-12の取得でHTTP 400。14日・136レースを保存し停止。23/36か月完了。 | [構築 #67](https://github.com/RYOkeiba/keiba/actions/runs/46590849015/job/142448130550) |
| 公開Release→探索→Pages | 未検証。下書きReleaseのみで本Releaseとmainの探索実行は確認できなかった。16:55 JSTのPages #9は別系統のデプロイ成功。公開中のJSONも直接照合できなかった。 | [Releases](https://github.com/RYOkeiba/keiba/releases) / [Pages #9](https://github.com/RYOkeiba/keiba/actions/runs/46602242022) |
| 11月29日停止指示と収集の整合 | 裁定待ち。12月1日16:54 JSTに定期収集が成功。これは収集の証跡であり、予測生成の証跡ではない。Issue #19 の停止範囲確認は継続。 | [収集 #3](https://github.com/RYOkeiba/keiba/actions/runs/46602159803) / [Issue #19](https://github.com/RYOkeiba/keiba/issues/19) |
| 構築の連鎖上限到達がモニターで分かるか | FAIL（合成再現）。`AUTO_CONTINUE=true`、`REMAINING=1` の継続ステップは手動再開の案内を書いて成功終了する。Pagesは成功した履歴ジョブ完了では再公開せず、次回公開でも最新実行の `success` だけを読み取るため、連鎖停止を区別できない。 | [継続処理](https://github.com/RYOkeiba/keiba/blob/a3f7d2df899b53d819b30d038488e8f69016066c/.github/workflows/build_alpha_data.yml#L207) / [Pagesの判定](https://github.com/RYOkeiba/keiba/blob/a3f7d2df899b53d819b30d038488e8f69016066c/.github/workflows/deploy_monitor.yml#L72) / [状態取得](https://github.com/RYOkeiba/keiba/blob/a3f7d2df899b53d819b30d038488e8f69016066c/.github/workflows/deploy_monitor.yml#L154) |

## 合成検査

対象SHAから継続ステップのシェル本体を取り出し、上記入力と一時ファイルの `GITHUB_STEP_SUMMARY` で実行した。終了コード0、サマリーには上限到達後の手動再開案内が残ることを確認した。続けて空のダッシュボードに `ALPHA_BUILD_STATUS=success` を渡して表示アダプターを実行し、`build_status=success`、`execution=UNAVAILABLE` を確認した。表示アダプターの既存セルフテストはPASS。

## 検査後の次の作業

1. 指揮官が Issue #19 で停止範囲を裁定する。GitHub Actions は稼働実績から判断し、古い運用メモと区別する。
2. 構築の再開前にHTTP 400の対象リクエストを確認する。
3. 連鎖結果をジョブ結論とは別に引き渡し、上限・手動待機・異常停止・公開完了をモニターで区別する修正を発行する。上限到達を次回のE2Eに含める。
4. 最終Releaseの公開後、探索サマリーの run ID と配信中の `dashboard_data.json` の `source_run_id` を突合する。PagesのCI成功だけで公開反映を合格にしない。

今回は監査資料と引き継ぎ記録のみ。保護対象と本番ロジックに差分はない。


## 共通前提との照合（2026-12-01 JST）

- **出力仕様の不一致を確認。** 確認時の [main の出力仕様](../specs/output-format.md) はモデル確率4位を△、5位を★としている。持ち主指定の序列は ◎＞○＞▲＞★＞△。[T-014 / PR #38](https://github.com/RYOkeiba/keiba/pull/38) に訂正案があり、確認時は未マージ。T-013 では指摘を記録し、仕様の確定と出力実装は T-014 に委ねる。
- **予測とモニターの同期は未検証。** 公開予測の同一レース・同一生成版を突合し、5頭が重複せず各印が一つずつあること、馬番・馬名・モデル勝率・理論タグ・数値証拠・反証条件が一致することを確認する。モニターが正本の選定と印を表示することを確認し、欠損データや古い生成版で正常表示になる場合は不合格として記録する。
- **市場比較は未実施。** 過去14回のPDCAで市場を上回らなかったことは持ち主共有の前提。先行情報の候補である発走前オッズ軌跡は、発走前の取得時刻と予測締切を照合し、締切後の値が特徴量に混入していないことを確認する。完全独立の新規実装で生成した事前予測を、調整に使っていない将来の同一レース集合で、確定オッズ由来の市場確率と事前固定の対数損失で比較する。比較指標・終了条件の固定記録と独立系統による再計算を判定の証跡とし、事前の終了条件に達した場合は「市場に勝てない」という結論も完成として記録する。

本番採用・評価基準の緩和・権限拡大は持ち主の判断に従う。
