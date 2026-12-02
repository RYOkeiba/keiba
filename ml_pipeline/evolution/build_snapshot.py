"""探索側データ（Lockbox 除外）から、時点分離した特徴量のスナップショットを作る（ローカル実行、コミットしない）。
特徴量は各レースより前の成績のみから計算する（リークなし）。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from class_level import class_level_of, class_level_policy_b  # noqa: E402
from collections import defaultdict
src, dst = sys.argv[1], sys.argv[2]
CLASS_V2 = "--class-level-v2" in sys.argv  # AF-EVO-FEAT-CLASS-01: 修正版（既定値の代わりに欠損フラグ）
races = json.load(open(src, encoding="utf-8"))
items = sorted(races.values(), key=lambda r: (r["race_date"], r["race_id"]))
horse_hist = defaultdict(list)   # horse_id -> list of (finish_pos, n)
jockey = defaultdict(lambda: [0, 0])   # jockey -> [in3, n]
trainer = defaultdict(lambda: [0, 0])
GRADE = {"G1": 1.0, "G2": 0.8, "G3": 0.6}
out = []
for r in items:
    hs = [h for h in r.get("horses", []) if h.get("horse_id") and h.get("finish_position") is not None]
    if len(hs) < 3 or not any(h["finish_position"] == 1 for h in hs):
        for h in hs:  # 履歴の更新だけ行う
            pass
    n = len(hs)
    horses = []
    for h in hs:
        hid = str(h["horse_id"]); past = horse_hist[hid]
        place = (sum(1 for p, _ in past if p <= 3) / len(past)) if past else None
        recent = [1.0 / p for p, _ in past[-3:]]
        jk = jockey[str(h.get("jockey_id"))]; tr = trainer[str(h.get("trainer_id"))]
        horses.append({"horse_id": hid, "place_rate_3": place,
                       "features": {"recent_form": sum(recent) / len(recent) if recent else 0.0,
                                    **({k: v for k, v in class_level_policy_b(r).items()} if CLASS_V2
                                       else {"class_level": GRADE.get(r.get("grade") or "", 0.3)}),
                                    "jockey_rate": jk[0] / jk[1] if jk[1] else 0.0,
                                    "trainer_rate": tr[0] / tr[1] if tr[1] else 0.0},
                       "finish_position": h["finish_position"]})
    if n >= 3 and sum(1 for h in hs if h["finish_position"] == 1) == 1:
        out.append({"race_id": r["race_id"], "race_date": r["race_date"],
                    "segment": "turf" if r.get("surface") == "turf" else "dirt", "horses": horses})
    # 結果を履歴に反映（以降のレースのため）
    for h in hs:
        hid = str(h["horse_id"]); horse_hist[hid].append((h["finish_position"], n))
        jk = jockey[str(h.get("jockey_id"))]; jk[1] += 1; jk[0] += h["finish_position"] <= 3
        tr = trainer[str(h.get("trainer_id"))]; tr[1] += 1; tr[0] += h["finish_position"] <= 3
json.dump({"snapshot_id": "release-exploration-cutoff-2025-10-01" + ("-classv2-B" if CLASS_V2 else ""), "races": out}, open(dst, "w", encoding="utf-8"), ensure_ascii=False)
print("races", len(out))
