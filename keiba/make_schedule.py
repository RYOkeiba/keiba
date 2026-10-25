#!/usr/bin/env python3
"""netkeiba のレース一覧から、今日〜3日後の JRA 平地 G1・G2 を探し、発走予定表に足す。
Claude に頼らない発走予定表の作成役（毎日 cron で実行）。金曜の予想係が書く分と重なっても race_id で重複を防ぐ。
使い方: make_schedule.py [--dry]
"""
import datetime as dt
import re
import sys
import time
import urllib.request

SCHED = "/home/ubuntu/keiba/state/schedule.tsv"
URL = "https://race.netkeiba.com/top/race_list_sub.html?kaisai_date={}"
JST = dt.timezone(dt.timedelta(hours=9))
GRADES = {"1": "G1", "2": "G2"}  # netkeiba の Icon_GradeType 番号（3=G3、10番台は障害など）

BLOCK = re.compile(r'<li class="RaceList_DataItem.*?</li>', re.S)
RID = re.compile(r'race_id=(\d{12})')
TITLE = re.compile(r'<span class="ItemTitle">([^<]+)</span>')
GRADE = re.compile(r'<div class="RaceList_ItemTitle">.*?Icon_GradeType(\d+)\b', re.S)
TIME = re.compile(r'RaceList_Itemtime">\s*(\d{1,2}:\d{2})')
LONG = re.compile(r'RaceList_ItemLong[^"]*">([^<]+)<')


def fetch(day):
    req = urllib.request.Request(URL.format(day.strftime("%Y%m%d")), headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", errors="replace")


def races(day, html):
    for b in BLOCK.findall(html):
        rid, title, grade, post, course = (m.group(1).strip() if m else None for m in
                                           (RID.search(b), TITLE.search(b), GRADE.search(b), TIME.search(b), LONG.search(b)))
        if not (rid and title and post and grade in GRADES):
            continue
        if course and "障" in course:
            continue
        yield (day.isoformat(), post, rid, f"{day.isoformat()}_{title}")


def main():
    dry = "--dry" in sys.argv
    try:
        known = {line.split("\t")[2] for line in open(SCHED, encoding="utf-8") if line.count("\t") >= 3}
    except FileNotFoundError:
        known = set()
    today = dt.datetime.now(JST).date()
    added = []
    for i in range(4):
        day = today + dt.timedelta(days=i)
        try:
            html = fetch(day)
        except Exception as e:
            print(f"{day}: 取得失敗 {type(e).__name__}", file=sys.stderr)
            continue
        for row in races(day, html):
            if row[2] in known:
                continue
            known.add(row[2])
            added.append(row)
        time.sleep(2)
    for row in added:
        print("追加" if not dry else "追加予定", *row)
    if added and not dry:
        with open(SCHED, "a", encoding="utf-8") as f:
            for row in added:
                f.write("\t".join(row) + "\n")


if __name__ == "__main__":
    main()
