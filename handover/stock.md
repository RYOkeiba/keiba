# 株部門 申し送り書（2026-10-25 11:1x JST 株課長 作成）

株の自動売買は 2026-10-24 に持ち主の決定で全部止めました。この書類は、残りの片付けとお金の引き上げを、誰が読んでも進められるようにするためのものです。
書き方: 【事実】=確認した事、【推定】=見込み（u=不確実さ 小/中/高）。秘密の値（設定ファイルの中身・パスワード・ウェブフックURL）は書いていません。

---

## ① 今の状態

### 止まっている物【事実 2026-10-25 11:11 JST に確認】
| 名前 | 何をする物 | 状態 |
|---|---|---|
| moomoo-bot.service | 本番の売買ボット | 停止・自動起動なし |
| moomoo-shadow.service | 試験用ボット（注文なし） | 停止・自動起動なし |
| moomoo-watchdog.timer | 見張り役（毎日） | 停止・自動起動なし |
| moomoo-monthly.timer | 月次レポート（毎月1日） | 停止・自動起動なし |
| moomoo-firewall.service | OpenD の通信の守り | 停止・自動起動なし |
| moomoo-opend.service | OpenD（使っていなかった） | 停止・自動起動なし |
| OpenD（tmux の opend） | moomoo との接続 | 切断済み（tmux に無い） |
| Claude の株の予約 4本 | 点検・ニュース等 | 削除済み（2026-10-24） |

### まだ残っている物【事実】（片付けは ③）
- 設定ファイル `/etc/moomoo-bot.env`（ある。root だけ読める。**取引パスワードとDiscordのウェブフックが入っている**）
- 管理者権限の許可 `/etc/sudoers.d/stockcheck`（あるはず。株課長からは中を見られない, u=小）
- 再起動の除外設定 `/etc/needrestart/conf.d/50-moomoo-bot.conf`（ある）
- 部品の置き場 `/etc/systemd/system/` の moomoo-* 8個（bot, shadow, firewall, opend, monthly.service/timer, watchdog.service/timer）
- 道具 `/usr/local/sbin/` の moomoo-notify, moomoo-watchdog.sh（と .bak 3個）, opend-firewall.sh, stockcheck-collect, stockcheck-notify（と .bak）
- ボット本体と記録 `/opt/moomoo-bot/`（約730MB。bot.log, orders_today.json, reports/, OpenD 本体, venv）
- 株課長の作業 `/home/ubuntu/stockcheck/`, 研究 `/home/ubuntu/research/{b2,c,d}`
- ユーザー `bot`（ボット専用のアカウント）
- moomoo アプリ側: サーバーが「登録端末」として残っている【推定 u=中】

---

## ② お金の状態

【事実】ボットの最後の記録（2026-10-23 の bot.log）
- 持ち株: SPYM 1株（10/22 に 90.237 USD で購入）
- 総資産 100.56 USD（株 約90 USD ＋ 現金 約11 USD）

【推定】
- 2026-10-24 に入金した 300,000 円のドル両替は 2026-10-26 07:03 JST 完了予定 → 約2,000 USD が増える（レートで変わる, u=中）
- ボットは止まっているので、買い足しは起きない

### 持ち主がアプリでやる手順（Claude は注文しない）
1. moomoo アプリ → SPYM を 1株 売る（米国の取引時間 = 日本の夜 22:30〜翌5:00。11/2 から 23:30〜翌6:00）
2. 受け渡しは約定の翌営業日（米国株は T+1）【推定 u=小】
3. ドルを円に両替（アプリの「為替」）
4. 円を登録銀行へ出金
5. 最後に確認: 口座の残高が 0 に近いか、出金が銀行に入ったか

---

## ③ 片付けの手順（出金が終わってから・持ち主の確認の後）

打つ人: **持ち主が Termius で**（Claude には管理者権限が無い）。上から順に。
1行ずつ打ち、エラーが出たら止めて、競馬主軸（今の長）に画面の文字を送ってください。

**⑤ 秘密の設定ファイルを消す（最優先）**
```
sudo shred -u /etc/moomoo-bot.env
```
確認: `sudo ls /etc/moomoo-bot.env` →「そのようなファイルはありません」なら成功
あわせて Discord → 株の通知チャンネル → 設定 → 連携サービス → ウェブフック → 削除

**① OpenD とアプリ側**（接続は切断済み）
- moomoo アプリ → 設定 → セキュリティ（端末の管理）→ サーバーの端末を削除 → ログインパスワードと取引パスワードを変更【推定 u=中：メニュー名は版で違う】

**⑦ 部品（unit）を外す**
```
sudo rm /etc/systemd/system/moomoo-*.service /etc/systemd/system/moomoo-*.timer
sudo systemctl daemon-reload
```
確認: `systemctl list-unit-files 'moomoo*'` → 何も出なければ成功

**② 通信の守りの道具・⑥ その他の道具を消す**
```
sudo rm /usr/local/sbin/moomoo-* /usr/local/sbin/opend-firewall.sh /usr/local/sbin/stockcheck-*
```

**③ 管理者権限の許可を消す**
```
sudo rm /etc/sudoers.d/stockcheck
sudo visudo -c
```
確認: 最後の行が「解析 OK」（parsed OK）なら成功。エラーなら何もせず相談

**④ 再起動の除外設定を消す**
```
sudo rm /etc/needrestart/conf.d/50-moomoo-bot.conf
```

**⑧ 記録を残してから本体を消す**（④の記録の残し方を先に）
```
mkdir -p ~/stock-archive
sudo tar czf ~/stock-archive/stock-records-20261025.tar.gz /opt/moomoo-bot/bot.log /opt/moomoo-bot/orders_today.json /opt/moomoo-bot/reports /home/ubuntu/stockcheck /home/ubuntu/research
sudo rm -rf /opt/moomoo-bot
```
確認: `ls -lh ~/stock-archive` に .tar.gz がある

**⑨ ボット用ユーザーを消す（最後）**
```
sudo userdel -r bot
```

**サーバー解約の場合**: 競馬のクラウド移行と動作確認が終わった後、Lightsail のサイトでインスタンスを削除。**固定IP（Static IP）とスナップショットも削除**（残すと料金が続く）。解約するなら ⑦〜⑨ は不要（サーバーごと消える）。ただし ⑤（Discord のウェブフック）と ①（アプリの端末削除・パスワード変更）は解約しても必要。記録が欲しければ ⑧ の tar を解約前にスマホ等へ移す（無くても約定は moomoo の取引報告で見られる）。

---

## ④ 記録の残し方

【事実】
- 約定は1件だけ: 2026-10-22 BUY SPYM 1株 @90.237 USD（手数料 約0.13 USD）。これから売却1件が加わる
- 月次レポートは1回も出ていない（初回予定 11/1 だったが停止）
- 正式な記録は moomoo の「取引報告書」「年間取引報告書」（アプリ・メールで届く）

【推定】
- 特定口座（源泉徴収あり）なので、株の売買益の確定申告は原則不要（u=小）。損益は数ドル程度
- ドルのまま置いた現金を円に戻すときの為替の損益は、株とは別の扱い（雑所得）になりうる。会社員で他の雑所得と合わせて年20万円以下なら申告不要の見込み（u=中。金額が小さいので影響はごく小さい）
- 心配なら、年間取引報告書（翌年1月）を保存しておけば十分

---

## ⑤ 研究と監査の結論（すべて注文なし）

| 件 | 結論 | 根拠 |
|---|---|---|
| 研究B'（200日ルールの改良3案） | 段階1まで。段階2は未実施で中止 | /home/ubuntu/research/b2/prereg.md |
| 研究C（買って持つを上回る案） | 選ぶ期間では A1（SPY/QQQ の勢い乗換）が合格、偶然でない確度 DSR 92.2%（基準95%未満）。試験用 A1 +16.59%/−29.7% vs 買って持つ +13.65%/−33.7%。持ち主指示で並走登録はしない | /home/ubuntu/research/c/results.md, prereg.md |
| 研究D（銘柄だけ変える QQQM/SPMO/VTI） | 合格なし → SPYM が劣る証拠なし。どの銘柄でも200日ルールは買って持つより年率が低く、下落は浅い | /home/ubuntu/research/d/results.md, prereg.md |
| 監査（第1報） | 維持・増額なし。リスク: 入金が損益に混ざる、損失上限が swing200 で効かない、エラー時の再試行が10秒ごと | /home/ubuntu/stockcheck/TASK-audit.md |
| 修正案 a,b,c と買い足し（案A） | 作成・試験 ALL_OK。shadow で並走開始したが 1日で停止。本番には入っていない | /home/ubuntu/stockcheck/proposals/20261024-abc/, /home/ubuntu/stockcheck/shadow/ |

全体の示唆【推定 u=中】: 税・手数料の後では、200日ルールは「もうけを増やす道具」ではなく「下落を浅くする保険」。少額ではサーバー代と手間が割に合わない（外部評価と同じ結論）。

---

## ⑥ 再発防止の教訓

1. **少額の自動売買はコストが勝つ**: 投資額100ドルにサーバー月12ドル＋Claude費用。始める前に「費用 ÷ 投資額」を計算する。
2. **入金・両替は損益と混ざる**: 日々の損益は「総資産の差」なので、入金日は大きなプラスに見える。入出金の記録を別に持つ。
3. **試験用の仕組みでも本物の口座を読むと事故の芽**: shadow は設定の順番の誤り（口座の種類を先に切り替えた）で起動直後に止まり、しかも終了せず固まった。起動直後の失敗は「必ず終了して再起動される」形にする。
4. **安全の自動判定に止められたら回り道をしない**: 権限の追加は持ち主の明示の承認と、一時的・最小の範囲で。今回はそれで守れた。
5. **報告を盛らない**: 監査第1報でリスクを大きく書きすぎ、後で訂正した。確認した事と推定を分ける。
6. **事前登録は大事、ただしデータの限界は先に確かめる**: 研究D で VTI のデータが 2012 年からしか無く、想定（2002年）と違った。決まりを書く前に「データがいつから取れるか」を確認する。
7. **秘密は一か所・最小権限**: 設定ファイルは root だけ読める形で、Claude は中身を一度も見ていない。片付けでは最初に消す。

---

## ⑦ 未完了・判断待ち

| 項目 | 誰が | 状態 |
|---|---|---|
| SPYM 1株の売却 → 両替 → 出金 | 持ち主（アプリ） | 未（両替完了 10/26 07:03 JST 以降） |
| 片付け ③ の実行 | 持ち主（Termius）、確認は今の長 | 出金完了待ち |
| moomoo の端末削除・パスワード変更 | 持ち主（アプリ） | 未 |
| Discord 株チャンネルのウェブフック削除 | 持ち主 | 未 |
| サーバー解約 | 持ち主（Lightsail） | 競馬のクラウド移行と動作確認待ち |
| 記録の保存（tar） | 持ち主 | 任意。解約するなら解約前 |
| 研究B' 段階2・--judge・並走 | — | 中止（再開しない） |
| 口座の解約 | 持ち主 | 判断待ち（残すなら放置で可, u=小） |
