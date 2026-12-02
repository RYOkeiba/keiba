"""時点分離の検査（リーク探針）: あるレースの結果を書き換えても、そのレース以前（同日を含む）の特徴量は変わらないこと。
引数: 探索側 exploration.json。ランダムに選んだ K 件のレースで検査する（決定的な seed）。"""
import copy, json, random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import horse_features as hf

def _key_feats(built):
    return {(x["race_id"], h["horse_id"]): (h["features"], h["missing"]) for x in built for h in x["horses"]}

def probe(races, k_checks=5, seed=20261201):
    base_races = sorted(races, key=lambda r: (r["race_date"], r["race_id"]))
    base = _key_feats(hf.build(base_races))
    rng = random.Random(seed)
    idx = rng.sample(range(len(base_races)), k_checks)
    report = []
    for i in idx:
        mutated = copy.deepcopy(base_races)
        tgt = mutated[i]
        for h in tgt["horses"]:  # 当該レースの結果だけを書き換える
            h["finish_position"] = 99; h["time_diff_sec"] = 77.0; h["last_3f_sec"] = 77.0; h["passage"] = "9-9"
        mut = _key_feats(hf.build(mutated))
        cutoff = tgt["race_date"]
        on_or_before = {r["race_id"] for r in base_races if r["race_date"] <= cutoff}  # 一度だけ作る
        changed_at_or_before = [key for key in base if key[0] in on_or_before and base[key] != mut.get(key)]
        report.append({"race_id": tgt["race_id"], "race_date": cutoff, "changed_on_or_before": len(changed_at_or_before)})
    return report

if __name__ == "__main__":
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    races = d["races"] if "races" in d else list(d.values())
    rep = probe(races)
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    assert all(r["changed_on_or_before"] == 0 for r in rep), "リーク: 当該レース以前の特徴量が結果の書換えで変化"
    print("PROBE PASS: 結果の書換えは当該日以前の特徴量を変えない")
