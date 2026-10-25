#!/usr/bin/env python3
"""【廃止・2026-10-25】複数レースを簡易版(出馬表+オッズのみ)でまとめて処理するスクリプト。

持ち主決定により「すべてを正式とする・対象はG3以上」に方針転換したため、このスクリプトの
役割(簡易版での大量処理)は廃止。以後は対象レースが年間約140と絞られたため、
全レースでprediction_prompt.mdの型1-6をフル適用する「正式版」のみを使う。
コードは参考用に残すが、新規実行はしない（methodology/collection_spec.md参照）。
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_netkeiba import fetch  # noqa: E402

try:
    from bs4 import BeautifulSoup
except ImportError:
    print("bs4が必要です", file=sys.stderr)
    sys.exit(1)

REPO = Path(__file__).resolve().parent.parent


def fetch_shutuba(race_id: str) -> list[dict]:
    html = fetch(f"https://race.netkeiba.com/race/shutuba.html?race_id={race_id}")
    soup = BeautifulSoup(html, "html.parser")
    horses = []
    for row in soup.select("tr.HorseList"):
        umaban_td = row.find("td", class_=re.compile(r"^Umaban\d+$"))
        name_td = row.find("td", class_="HorseInfo")
        jockey_td = row.find("td", class_="Jockey")
        if not (umaban_td and name_td):
            continue
        horses.append({
            "umaban": umaban_td.get_text(strip=True),
            "name": name_td.get_text(strip=True),
            "jockey": jockey_td.get_text(strip=True) if jockey_td else "",
        })
    return horses


def fetch_odds(race_id: str) -> dict:
    raw = fetch(f"https://race.netkeiba.com/api/api_get_jra_odds.html?race_id={race_id}&type=1&action=init")
    data = json.loads(raw)
    odds_map = data.get("data", {}).get("odds", {}).get("1", {})
    # {umaban(zero-padded): [odds, fukusho_min, ninki]}
    return {str(int(k)): v for k, v in odds_map.items()}


def run_race(race_id: str, title: str, post: str) -> dict:
    horses = fetch_shutuba(race_id)
    odds = fetch_odds(race_id)
    for h in horses:
        o = odds.get(h["umaban"])
        h["odds"] = float(o[0]) if o else None
        h["ninki"] = int(o[2]) if o else None
    horses_sorted = sorted([h for h in horses if h["ninki"]], key=lambda h: h["ninki"])
    return {"race_id": race_id, "title": title, "post": post, "horses": horses, "top3": horses_sorted[:3]}


def write_files(result: dict, date: str = "2026-10-25"):
    race_dir = REPO / "data" / "races" / f"{date}_{result['title'].replace(' ', '')}"
    race_dir.mkdir(parents=True, exist_ok=True)
    horses_lines = "\n".join(
        f"| {h['umaban']} | {h['name']} | {h['jockey']} | {h['odds']} | {h['ninki']} |"
        for h in sorted(result["horses"], key=lambda x: int(x["umaban"]))
    )
    (race_dir / "collection.md").write_text(f"""# 収集ファイル（簡易版・量優先モード）

- レース: {result['title']} / race_id {result['race_id']} / 発走{result['post']} JST
- 深度: 簡易（出馬表+オッズのみ。持ち主指示による量優先モード）

## 出馬表・オッズ
| 馬番 | 馬名 | 騎手 | 単勝オッズ | 人気 |
|---|---|---|---|---|
{horses_lines}
""", encoding="utf-8")

    top3 = result["top3"]
    marks = ["◎", "○", "▲"]
    pred_lines = "\n".join(
        f"- {marks[i]} {h['name']}（{h['ninki']}番人気 {h['odds']}倍）"
        for i, h in enumerate(top3)
    )
    (race_dir / "prediction.md").write_text(f"""# {result['title']} 予想（簡易版）

発走{result['post']} JST。型4簡易版（オッズ上位3頭をそのまま印に採用。量優先モードにつき
型1-3,5,6は省略）。

{pred_lines}

※本番帳簿には記録しない。仮想のお金です。
""", encoding="utf-8")
    return race_dir


if __name__ == "__main__":
    import csv
    races_csv = sys.argv[1] if len(sys.argv) > 1 else None
    if not races_csv:
        print("使い方: batch_simple_cycle.py <race_id,title,post の行を含むCSVファイル>", file=sys.stderr)
        sys.exit(1)
    with open(races_csv, encoding="utf-8") as f:
        for row in csv.reader(f):
            if not row or row[0].startswith("#"):
                continue
            rid, title, post = row
            try:
                result = run_race(rid, title, post)
                d = write_files(result)
                print(f"OK {title} -> {d}")
            except Exception as e:
                print(f"NG {title}: {type(e).__name__} {e}", file=sys.stderr)
