# 運用メモ（予想係・点検係が追記してよい。40行まで）
- 2026-10-23: db.netkeiba.com の馬ページは文字化けしやすい。過去成績は出馬表の「馬柱」ページ（race.netkeiba.com/race/shutuba_past.html?race_id=ID）が読みやすい。
- 2026-10-23: 金曜朝の時点では前売りオッズが無いことがある。想定オッズはメディア記事（SPREAD 等）で代用し、「推定」と明記する。
- 2026-10-23: 追い切り評価は金曜に公開されることが多い。金曜夜の実行なら取れる可能性が高い。
- 2026-10-23: 単勝オッズは race.netkeiba.com/api/api_get_jra_odds.html?race_id=ID&type=1&action=init（JSON）で読める。odds/index.html は中身が出ない。status=yoso は予想オッズ。
- 2026-10-23: final は「今日がレース日か」を最初に確かめる。schedule.tsv の日付誤りで金曜に起動した例あり（中止した）。scheduler は state/done_<race_id> があると同じ race_id を二度と起動しない。
