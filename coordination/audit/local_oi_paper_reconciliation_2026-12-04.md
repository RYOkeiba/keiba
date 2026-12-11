# 大井の紙上ロックと仮想精算の照合（2026-12-04）

実購入なし。すべて JST。登録12件、15〜75分の規定窓内4件、75分より早い発走前プラン2件、プランなし6件（1〜6R）。早着2件は締切前の事実として記録するが、通常の運用実績や仮想精算には入れない。

| レース | 発走 | API初出 | main初出 | 判定／投資・払戻・損益 |
|---|---:|---:|---|---|
| 7R | 17:45:00 | 17:22:27 | [`4ee82899`](https://github.com/RYOkeiba/keiba/commit/4ee8289955635e3f26856e9e90ef67677b662068) | 仮想精算 10000 / 5800 / -4200 円 |
| 8R | 18:20:00 | 17:32:53 | [`b141a83b`](https://github.com/RYOkeiba/keiba/commit/b141a83b7f4e26378f802e1ecdeca0a0be40e572) | 仮想精算 10000 / 6500 / -3500 円 |
| 9R | 18:55:00 | 17:54:04 | [`9b5e0ba3`](https://github.com/RYOkeiba/keiba/commit/9b5e0ba3c6594ca8a969787066a8e3ceb11cb1fb) | 仮想精算 10000 / 10400 / 400 円 |
| 10R | 19:30:00 | 17:54:46 | [`7b832d0e`](https://github.com/RYOkeiba/keiba/commit/7b832d0e5919580bfa5cb14a7a1dffcc88004c32) | 発走前だが75分より早い。通常窓のreceipt・精算には不算入 |
| 11R | 20:10:00 | 17:58:30 | [`d3bcf10a`](https://github.com/RYOkeiba/keiba/commit/d3bcf10ac9148d487100eab0606e9e2756745801) | 発走前だが75分より早い。通常窓のreceipt・精算には不算入 |
| 12R | 20:50:00 | 20:28:55 | [`17cf8cfe`](https://github.com/RYOkeiba/keiba/commit/17cf8cfe59b857d241b5cdc9d886261405da4271) | 公式未検証または未対応の払戻：精算保留 |

初出の親に同じレースのプランがなく、main のプランと一致することを照合。7R・12RはFRIDAYのAPI実行、8〜11Rは一時対応時のJARVISによるAPI経路の報告とGitHub実データの照合による。Actionsが生成した署名付き証跡や無人運転の実績ではない。

12Rの20:10試行は公式番組HTTP 429で中止。許可された単独の新規パスは20:28に3ページともHTTP 200。初回と再試行の結果は別扱い。

公式払戻表: https://www.keiba.go.jp/KeibaWeb/TodayRaceInfo/RefundMoneyList?k_raceDate=2026%2F12%2F04&k_babaCode=20 ／取得 2026-12-04T20:58:03.946054+09:00 ／HTML SHA-256 `f83ec990be05c4e6f66175e2a4ece4e8e74822999ea4332672eeb8139f54bc9f`。

2026-12-03の7件、他場、中央・本番ロジックは変更しない。
