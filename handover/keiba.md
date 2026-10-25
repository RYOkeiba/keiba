# 競馬 申し送り書（全体の長＝クラウド会話「競馬主軸(すべての長)」session_017TF8DeQUAHdzSGTLNvW8nY 向け）2026-10-25 作成

## 目次
1. [0. 一言](#0-一言)
2. [1. 仕組み（サーバー版・現行の本番）](#1-仕組みサーバー版・現行の本番)
3. [2. 帳簿（Google スプレッドシート）](#2-帳簿google-スプレッドシート)
4. [3. 判定（事前登録 2026-10-23）](#3-判定事前登録-2026-10-23)
5. [4. 予約タスク（claude.ai 側。今は競馬主軸宛、persistent_session_id=session_018mVHcCyP99iPPZh1sEB7Hi）](#4-予約タスクclaudeai-側今は競馬主軸宛persistent_session_idsession_018mvhccyp99ippzh1seb7hi)
6. [5. 利用枠・運用ルール](#5-利用枠・運用ルール)
7. [6. クラウド移行（持ち主承認、今すぐ開始）](#6-クラウド移行持ち主承認今すぐ開始)
8. [7. これまでの成績と反省（2026-10-25 11:20 JST 時点）](#7-これまでの成績と反省2026-10-25-1120-jst-時点)
9. [8. 未完了・判断待ち](#8-未完了・判断待ち)
書いた人: 競馬課長（サーバー版の担当。長の部下）。秘密の値は書いていない。事実と推定（u=）を分ける。

## 0. 一言
持ち主の依頼: 重賞（JRA G1/G2 平地）の予想を自動で「情報収集→予想→結果取得→反省→考え方に反映」し、帳簿をつける。仮想のお金のみ（馬券は買わない）。1レース5,000円、通知は Discord。判定日 2027-04-30。株は 2026-10-24 に全停止、競馬が主軸。サーバー（Lightsail）は解約予定でクラウドへ移行中。

## 1. 仕組み（サーバー版・現行の本番）
場所 /home/ubuntu/keiba。実行は cron（UTC表記。JST は +9h）。
- `43 11 * * 0,1,5 run.sh` = 金・日・月 20:43 JST: 結果の記録・金曜の仮予想・月次見直し（prompt.md）
- `43 11 * * 2 run.sh check` = 火 20:43 JST: 週次点検（check_prompt.md）
- `*/5 * * * * scheduler.sh` = 当日の最終決定の起動役。state/schedule.tsv（日付⇥発走⇥race_id⇥レースID）を見て、発走50分前〜17分前に `run.sh final` を起動。state/done_<race_id> があれば二度起動しない。
- `7 0,4 * * * make_schedule.py` = 毎日 9:07・13:07 JST、netkeiba の一覧から今日〜3日後の G1/G2 平地を schedule.tsv に追記（障害は除外。logs/schedule.log）。
- 追加予定（承認済 2026-10-24、10/25 21:35 JST の確認の後）: `43 11 * * 6 run.sh mid` = 土 20:43 JST の中間見直し（mid_prompt.md。明日の仮予想を枠順・追い切り・前日オッズで見直す。O列は仮のまま、R列に記録。netkeiba 合計10頁まで）。初回 10/31。
- run.sh: モード auto / manual / check / mid / final。flock で多重起動防止。空きメモリ300MB未満で休む。guard.py の判定に通らないと休む。`claude -p`（dontAsk、Bash禁止、許可ツールはシート4種・WebFetch/WebSearch・keiba配下の限定 Read/Edit）。final の締切は発走12分前（残り300秒未満なら起動しない）。終了後 guard.py record で state/usage.tsv に費用・枠を記録、notify.py で Discord 送信、ログ60日で削除。
- 指示文: prompt.md（A結果→B金曜予想→月次見直し。考え方の変更は 1・4・7・10月のみ・1回最大2か所・結果10レース以上）、final_prompt.md（当日の最終決定。O=確定、P=時刻、Q=変更理由。最大15頁）、mid_prompt.md、check_prompt.md、notes.md（運用メモ・40行まで）。
- guard.py: 株の時間は今は無効にしてよい（株停止）。ただしコード上は平日22:20〜0:15等で休む設定が残っている（u=要見直し: 株停止で不要。変えるなら.bak）。枠: 5h≥80% か 7d≥85% で休む（final は 90%/95%）。`guard.py hot`: 黒板 /home/ubuntu/hot.md の「枠」行が 5h≥60% か STOP（STOP=NO は除く）なら軽処理（取得5頁・必須の書込と通知のみ）。final は対象外。
- 通知: notify.py（Discord ウェブフック、1990文字、3回再試行）。ウェブフックは keiba/.webhook（600・秘密・表示しない）。

## 2. 帳簿（Google スプレッドシート）
id 1oQEZ1SyEDTYI5QEKd7j1S8I2HmfRDpR8D4ci-NUIBoE。コネクタ（Google Sheets）で読み書き。
- タブ: 集計 / 帳簿 / 比較 / 予想 / 結果と反省 / 考え方 / 変更履歴 / 点検。
- 集計: B3=1レースの予算5,000、B23=判定日 2027-04-30。式は SUMPRODUCT（帳簿 G:G/J:J の ○×返還）。**式は直さない**。追記で行がずれるので全列参照。
- 帳簿: 1買い目1行 [レースID, 日, レース名, 格, 券種, 買い目, 金額, H払戻倍率, I的中(仮→未→○/×/返還/取消), J払戻円, K収支(ARRAYFORMULA・書かない), Lメモ]。
- 予想: A〜Q（O=仮/確定、P=最終時刻、Q=最終の理由）＋R=土曜見直し（予定）。比較: 1番人気の単勝を予算全額（H列の式、I列は式で書かない）。
- 数値は必ず数値で書く（文字列にしない）。シートの追記は append_values、更新は update_values。

## 3. 判定（事前登録 2026-10-23）
2027-04-30: AI の回収率が比較（毎レース1番人気単勝）を上回り、結果の出たレースが20以上なら合格。物差しは変えない。クラウド移行・土曜見直しの追加でも不変（前向きの成績のみで判定）。案2・案3（情報拡充・過去3年の事後検証）は持ち主が不承認、実施しない。

## 4. 予約タスク（claude.ai 側。今は競馬主軸宛、persistent_session_id=session_018mVHcCyP99iPPZh1sEB7Hi）
- trig_017AfgWxMgeB4z9KqR5CxE7T: 10/25 15:05 JST 菊花賞の最終決定の確認（異常のみ Discord）
- trig_01CpdtV8ao9NSKPC34EXLJPP: 10/25 21:35 JST 結果確認＋cron に mid を追加（持ち主へ Discord 1〜2行）
- trig_01SpQhvySkkgPMt1PNXhUUWD: 10/25 22:05 JST repo 接続とコード移送
- trig_01Vxb7scqTWV2AuJZZWXwXHD: 10/26 10:13 JST 組織点検（読むだけ→audit/result.md）
- trig_01CwGm99cKpLE8697cRgrKKd: 毎週火 21:31 JST 週次報告（持ち主へ Discord、異常なしは短く）
- trig_01CTzmXUm8MqqfSx2vL3CANP: 毎週土 9:45 JST Gmail ログイン見張り（読むだけ。出金・株の片付け完了まで）＋月初の費用1行
- trig_01JUvs1Q34f5rdQhoyqwGasX: 10/31 20:35 JST の mid 初回確認（異常のみ）
移行後はクラウド側の予約タスク（create_new_session_on_fire）へ置き換える（§6）。

## 5. 利用枠・運用ルール
- Pro プラン内（追加課金なし）。5h 80% / 7d 85% 超で重作業停止（当日の最終決定のみ 90%/95%）。観測: 10/25 クラウド 5h=21%、7d=66%。超えそうなら競馬を減らす。
- 返事は短く（結論→数字）。受領確認だけの返信は送らない。異常なしは火曜の週次にまとめる。AI間連絡は電報体（1行 Key=Value|）。
- 馬券は買わない。秘密（.webhook、/etc/moomoo-bot.env、ウェブフックURL、取引パスワード）は表示しない。持ち主確認が要る操作: 注文、金額・銘柄、本番/模擬、再起動、OpenD 停止、apt、sudo、課金、秘密、売買ルール。netkeiba は少なめのアクセス（2秒以上空ける）。
- 指揮系統（2026-10-25 持ち主訂正）: 持ち主 → 競馬主軸＝クラウド会話 session_017TF8DeQUAHdzSGTLNvW8nY（全体の長）→ 競馬課長 session_018mVHcCyP99iPPZh1sEB7Hi（サーバー版）／株課長 session_01BwuBG6UYURsRgWRgLy8Nim（片付けのみ）。投資部長は退任。CLAUDE.md/docs の修正は .bak-日時 を取ってから。

## 6. クラウド移行（持ち主承認、今すぐ開始）
- 目的: Lightsail 解約のため、クラウド（Claude Code on the web＋予約タスク）だけで運用。計画 keiba/migration_plan.md（§5 メール、§6 訂正）。
- 済み: GitHub 非公開 RYOkeiba/keiba（コード第1便 commit 3cc6dbd を main に保存済）。クラウドから netkeiba HTTP200。クラウド環境 env_016wiQbXPwQmPyYYrG6HkcDk に KEIBA_DISCORD_WEBHOOK=SET、送信テスト204。Gmail 送信テスト1通（持ち主宛のみ）。※サーバーからは git の認証が無く push できない→クラウドのセッションに内容を渡して保存させている。
- 通知: Discord 主（変数名 KEIBA_DISCORD_WEBHOOK、予備 DISCORD_WEBHOOK）、失敗時のみ Gmail（moonooryoo@gmail.com 宛のみ）。持ち主がウェブフックを作り直して同名変数に再設定する予定（旧値は会話に露出）→再設定後に【テスト】1通で確認。
- 残り手順: (1) 残りのファイル移送（bucho.md・stock.md・migration_plan.md はサーバー内。必要なら依頼） (2) クラウドの予約タスク作成（connectors=["Gmail","Google Sheets"]）。state/done・schedule・メモはシートの新タブ「状態」「メモ」へ (3) 当日 final: 金曜の auto がレース毎に1回限りの予約タスク（発走50分前）を作る。作れなければ土日 14:23/15:03 JST 固定2本（u=中） (4) 枠ガードはシート「状態」の枠セルを読む。クラウド内から自分の使用率は読めない（u=高）。rate_limit_event を各実行の最初に1回見る案もある (5) 並走①10/31–11/1、②11/7–11/8（帳簿の写し、通知頭に【並走】）、切替 11/9（サーバーの競馬 cron を止める＝持ち主確認）、退避 11/10–16、解約は持ち主承認後。
- 持ち主の残作業: 10/26 朝 アプリで SPYM 売却→円転→銀行出金（「出金した」連絡待ち）、ウェブフック作り直し、11/10–16 moomoo の登録端末削除・PW変更・株 Discord ウェブフック削除・Lightsail 解約（固定IP・スナップショット含む）。
- 株の片付け（出金後・持ち主確認要）: 株課長へ指示（/etc/moomoo-bot.env の shred 最優先、sudoers.d/stockcheck、needrestart conf、/usr/local/sbin moomoo-*、unit6本、/opt/moomoo-bot→約定記録 tar.gz 保存、userdel bot）。

## 7. これまでの成績と反省（2026-10-25 11:20 JST 時点）
- 結果の出たレース 0（予想1: 菊花賞 10/25 15:40 発走。仮予想済み、最終決定 14:50 起動予定）。集計は全て 0。
- 動作確認済み: 予想・final のテスト（10/23）、scheduler の起動、guard、再起動後。本番の結果記録と当日 final は 10/25 が初回（u=低リスクだがまだ未実測）。
- 過去の不具合と対処: クラウド routine はコネクタ無し・Discord不通→サーバー cron へ。Write ルール不一致→Edit ルール。金額が文字列→数値化＋式を許容。範囲参照のずれ→全列参照。prompt.md 破損→.bak から復元。final テストが当日以外で拒否→test 引数。
- 気づき（u=中）: usage.tsv に 10/23 20:43 の auto が費用0・5h=100% の行がある（枠が尽きて空振りした可能性。run 開始時に guard が休む判定をするため、通常は出ない）。次回確認。
- 費用の目安: 点検 0.48 USD/回、final 0.37–0.50 USD/回、5h 枠への影響は小さい。

## 8. 未完了・判断待ち
- 10/25 15:05 最終決定確認、21:35 結果確認＋mid の cron 追加。
- ウェブフック作り直し後のテスト。
- 持ち主の出金完了連絡 → 株の片付け指示（株課長へ）。
- 10/26 10:13 組織点検（audit/result.md）。
- 並走・切替・解約の日程（§6）。切替時に CLAUDE.md の指揮系統を「クラウドの競馬主軸」に更新、hot.md は読むだけの黒板→クラウドではシート「状態」へ置換。
- guard.py の株の時間の扱い見直し（任意）。
