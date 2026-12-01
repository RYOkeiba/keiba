#!/usr/bin/env python3
"""過去レース結果の参照インデックス（JRA・G1〜G3の平地重賞のみ）。

1レース1行。機械可読（CSV/JSON）と人が読める一覧（Markdown）を出す。
正本データは Release のデータセット。本インデックスは参照用で、正本ではない。

使い方:
  python3 ml_pipeline/race_index.py --input <historical_races.json> --out-dir data/reference --monitor-dir monitor/public
  python3 ml_pipeline/race_index.py --selftest
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

FLAT_GRADES = ("G1", "G2", "G3")  # 障害重賞(JG1/JG2)は対象外（平地重賞のみ）
COLUMNS = [
    "race_id", "race_date", "basho", "race_name", "grade", "surface", "distance_m",
    "track_condition", "head_count",
    "win_umaban", "win_name", "win_odds",
    "second_umaban", "second_name", "third_umaban", "third_name",
]


def _win_odds(horse: dict):
    odds = horse.get("odds")
    return float(odds) if isinstance(odds, (int, float)) else None


def _row(race: dict):
    horses = sorted(
        (h for h in race.get("horses", []) if isinstance(h.get("finish_position"), int)),
        key=lambda h: h["finish_position"],
    )
    top = {h["finish_position"]: h for h in horses[:3]}
    winner = top.get(1)
    row = {
        "race_id": race.get("race_id"),
        "race_date": race.get("race_date"),
        "basho": race.get("basho"),
        "race_name": race.get("race_name"),
        "grade": race.get("grade"),
        "surface": race.get("surface"),
        "distance_m": race.get("distance_m"),
        "track_condition": race.get("track_condition_raw"),
        "head_count": race.get("head_count"),
        "win_umaban": winner.get("umaban") if winner else None,
        "win_name": winner.get("horse_name") if winner else None,
        "win_odds": _win_odds(winner) if winner else None,
        "second_umaban": top[2].get("umaban") if 2 in top else None,
        "second_name": top[2].get("horse_name") if 2 in top else None,
        "third_umaban": top[3].get("umaban") if 3 in top else None,
        "third_name": top[3].get("horse_name") if 3 in top else None,
    }
    return row


def build_index(races: dict) -> list[dict]:
    rows = []
    for race in races.values():
        if race.get("grade") not in FLAT_GRADES:
            continue
        if not race.get("race_date") or not race.get("horses"):
            continue
        rows.append(_row(race))
    rows.sort(key=lambda r: (r["race_date"], r["race_id"]))
    return rows


def write_outputs(rows: list[dict], out_dir: Path, monitor_dir: Path | None, source_note: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "race_index.csv", "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({c: row.get(c) for c in COLUMNS})
    payload = {"source_note": source_note, "races": rows}
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    (out_dir / "race_index.json").write_text(text, encoding="utf-8")
    lines = [
        "# 過去レース結果の参照インデックス（JRA・G1〜G3）",
        "",
        f"出典: {source_note}",
        "正本は Release のデータセット。本一覧は参照用。",
        "",
        "| 日付 | 競馬場 | レース名 | 等級 | 馬場 | 1着 | 2着 | 3着 | 1着単勝オッズ |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        def name(u, n):
            return f"{u} {n}" if u is not None else "-"
        odds = "-" if r["win_odds"] is None else f"{r['win_odds']:.1f}"
        lines.append(
            f"| {r['race_date']} | {r['basho']} | {r['race_name']} | {r['grade']} | "
            f"{r['track_condition'] or '-'} | {name(r['win_umaban'], r['win_name'])} | "
            f"{name(r['second_umaban'], r['second_name'])} | {name(r['third_umaban'], r['third_name'])} | {odds} |"
        )
    (out_dir / "race_index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if monitor_dir is not None:
        monitor_dir.mkdir(parents=True, exist_ok=True)
        (monitor_dir / "race_index.json").write_text(text, encoding="utf-8")


def selftest() -> None:
    races = {
        "1": {"race_id": "1", "race_date": "2025-11-30", "basho": "東京", "race_name": "ジャパンカップ",
              "grade": "G1", "surface": "turf", "distance_m": 2400, "track_condition_raw": "良",
              "head_count": 3, "horses": [
                  {"umaban": 8, "horse_name": "A", "finish_position": 1, "odds": 4.0},
                  {"umaban": 9, "horse_name": "B", "finish_position": 2, "odds": 5.0},
                  {"umaban": 16, "horse_name": "C", "finish_position": 3, "odds": 9.0}]},
        "2": {"race_id": "2", "race_date": "2025-11-16", "basho": "中山", "race_name": "未勝利",
              "grade": None, "horses": [{"umaban": 1, "horse_name": "D", "finish_position": 1}]},
        "3": {"race_id": "3", "race_date": "2025-11-02", "basho": "中山", "race_name": "障害",
              "grade": "JG1", "horses": [{"umaban": 1, "horse_name": "E", "finish_position": 1}]},
    }
    rows = build_index(races)
    assert [r["race_id"] for r in rows] == ["1"], rows
    assert rows[0]["win_umaban"] == 8 and rows[0]["third_name"] == "C"
    assert rows[0]["win_odds"] == 4.0 and rows[0]["track_condition"] == "良"
    print("race_index.py 自己テストOK（G1〜G3の平地のみ、障害・無等級を除外、1着・2着・3着の抽出）")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--input")
    ap.add_argument("--out-dir", default="data/reference")
    ap.add_argument("--monitor-dir")
    ap.add_argument("--source-note", default="local cache (partial). Regenerate from Release alpha-factory-data-v1 when published.")
    args = ap.parse_args()
    if args.selftest:
        selftest()
        return 0
    if not args.input:
        ap.error("--input が必要")
    races = json.loads(Path(args.input).read_text(encoding="utf-8"))
    rows = build_index(races)
    write_outputs(rows, Path(args.out_dir), Path(args.monitor_dir) if args.monitor_dir else None, args.source_note)
    print(f"{len(rows)} races written to {args.out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
