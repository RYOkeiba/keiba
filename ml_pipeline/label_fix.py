#!/usr/bin/env python3
"""label_fix: 旧ラベル(target_mod)で作った予測キャッシュの各行に、真の1着フラグ`target`を付与する(PDCA#12)。

旧キャッシュの行は(race_id, race_date, odds, model_prob, target_mod)のみで、馬の識別情報を持たない。
歴史キャッシュ(historical_races.json)の馬の並び(horse_idありの馬、cache_to_feature_rowsと同順)と照合し、
**頭数が一致し、かつ全馬のオッズが一致するレースだけ**に`target`(finish_position==1)を付ける。
不一致のレースは推測で埋めず、そのレースの行を除外して数を報告する。
また付与後に「真の1着 ⇒ target_mod=1」が成り立つこと(取り違えが無いこと)を検証する。
"""
from __future__ import annotations


def ensure_true_labels(cache: dict, races: dict) -> dict:
    """キャッシュ内の全行(valid/test、全スコープ・モデル・窓)に`target`を付与する(破壊的)。
    既に全行が`target`を持つキャッシュは何もしない。戻り値は統計(レース数・付与成功・除外)。"""
    stats = {"races": 0, "mapped": 0, "dropped": 0, "dropped_ids": set(), "skipped": False}
    verdict: dict[str, bool] = {}
    for scope in cache["scopes"].values():
        for windows in scope["models"].values():
            for w in windows:
                for key in ("valid", "test"):
                    rows = w[key]
                    if rows and all("target" in r for r in rows):
                        stats["skipped"] = True
                        continue
                    by_race: dict[str, list[dict]] = {}
                    for r in rows:
                        by_race.setdefault(r["race_id"], []).append(r)
                    keep = []
                    for rid, rs in by_race.items():
                        if rid not in verdict:
                            verdict[rid] = _try_label(rs, races.get(rid, {}))
                        elif verdict[rid]:
                            _try_label(rs, races.get(rid, {}))  # 同じレースが別の窓・別モデルにも現れる
                        if verdict[rid]:
                            keep.extend(rs)
                    w[key] = keep
    stats["races"] = len(verdict)
    stats["mapped"] = sum(verdict.values())
    stats["dropped_ids"] = {r for r, ok in verdict.items() if not ok}
    stats["dropped"] = len(stats["dropped_ids"])
    return stats


def _try_label(rows: list[dict], race: dict) -> bool:
    horses = [h for h in race.get("horses", []) if h.get("horse_id")]
    if len(horses) != len(rows):
        return False
    for h, r in zip(horses, rows):
        if h.get("odds") != r.get("odds"):
            return False
        won = 1 if h.get("finish_position") == 1 else 0
        if won and "target_mod" in r and not r["target_mod"]:
            return False  # 真の1着がtarget_mod=0は定義上あり得ない(取り違えの検出)
    for h, r in zip(horses, rows):
        r["target"] = 1 if h.get("finish_position") == 1 else 0
    return True


if __name__ == "__main__":
    races = {
        "ok": {"horses": [{"horse_id": "a", "odds": 2.0, "finish_position": 2}, {"horse_id": "b", "odds": 3.0, "finish_position": 1},
                          {"horse_id": None, "odds": 9.0, "finish_position": 3}]},
        "bad_odds": {"horses": [{"horse_id": "a", "odds": 2.5, "finish_position": 1}, {"horse_id": "b", "odds": 3.0, "finish_position": 2}]},
        "bad_len": {"horses": [{"horse_id": "a", "odds": 2.0, "finish_position": 1}]},
        "swap": {"horses": [{"horse_id": "a", "odds": 2.0, "finish_position": 1}, {"horse_id": "b", "odds": 3.0, "finish_position": 2}]},
    }
    def rows(rid, tm):
        return [{"race_id": rid, "odds": o, "model_prob": .5, "target_mod": t} for o, t in tm]
    cache = {"scopes": {"S": {"models": {"M": [
        {"valid": rows("ok", [(2.0, 1), (3.0, 1)]) + rows("bad_odds", [(2.0, 1), (3.0, 0)]),  # ハナ差の2着(a)もtarget_mod=1
         "test": rows("bad_len", [(2.0, 1), (3.0, 0)]) + rows("swap", [(2.0, 0), (3.0, 1)])},   # target_modが1着と逆: 取り違え
        {"valid": rows("ok", [(2.0, 1), (3.0, 1)]), "test": []},
    ]}}}}
    st = ensure_true_labels(cache, races)
    w0 = cache["scopes"]["S"]["models"]["M"][0]
    assert [r["target"] for r in w0["valid"]] == [0, 1], "ハナ差の2着(target_mod=1)は真の勝ちにならない"
    assert w0["test"] == [], "不一致(頭数/オッズ/取り違え)のレースは除外される"
    assert st["mapped"] == 1 and st["dropped"] == 3 and st["dropped_ids"] == {"bad_odds", "bad_len", "swap"}, st
    assert [r["target"] for r in cache["scopes"]["S"]["models"]["M"][1]["valid"]] == [0, 1], "別の窓の同じレースも付与される"
    st2 = ensure_true_labels(cache, races)
    assert st2["dropped"] == 0 and st2["skipped"], "付与済みなら何もしない"
    print("label_fix.py 自己テストOK(ハナ差2着は勝ちにならない・不一致レースは除外・冪等)")
