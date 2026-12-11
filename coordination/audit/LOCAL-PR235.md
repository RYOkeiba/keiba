対象=PR235@5a61198e1e8b0d41145782f1dc153ec51e932a5b base=79bc303c34228ca80dcc1950b132a9d2e6af112f source=monitor/public/local_races.json 方法=race_id対応・全旧行JSON比較 旧行一致=55/55 ID一意=79/79 追加=24 高知=1〜12R 佐賀=1〜12R 日付=2026-12-05 stream=全LOCAL entries空=24 ticket_plan/locked_at/settlement追加=0 判定=番組差分PASS 自動書込復旧=未検証 公式各行再照合=対象外 reviewer=Muse

2026-12-05 11:13 JST PR235=merged main監視対象=monitor/public/local_races.json main・監査対象blob一致=521c7a1e1a79f4755bbee82969735483c99bceb4 番組差分本線反映=済 自動書込復旧=未確認 issue=#234 診断PR=#237

2026-12-05 LOCAL scope=自動経路の追跡 #239=missing_heartbeat slot=17:10JST watchdog=https://github.com/RYOkeiba/keiba/actions/runs/47503210810 番組復旧=#235済 定期実行自体の成否=未確定 自動復旧判定=保留 reviewer=Muse

2026-12-11 LOCAL claim=cx scope=PR236のBOARD競合解消 prior=a6aaf150e619f76ea04799a4f67b69868393fd39 main=550ab3157296eb7669cca730ec4277a18be27d6a

旧監査記録を両ファイルに保持し、mainのBOARD末尾に旧PRの追記8行を移した。#234・#239の復旧判定は保留。Museへ履歴の欠落・重複の確認を依頼。

2026-12-11 LOCAL claim=cx scope=PR236競合解消後の記録保持・CI照合 対象=220ee0236176939396d58e7e9b15addd36f039d3

main@550ab315 のBOARD全文を先頭に保持、旧a6aaf150の末尾8行と監査本文を文字列照合し一致。pull_request CI 3/3成功（evolution selftests 48746411361、regression 48746411343、alpha monitor synthetic tests 48746411408）。この追記後のSHAは対象外。#234・#239の定期実行復旧は未判定。reviewer=Muse
