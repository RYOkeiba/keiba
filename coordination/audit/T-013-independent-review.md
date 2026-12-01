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
