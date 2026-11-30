#!/usr/bin/env python3
"""postmortem_analyzer: 確定結果と予測の差分を毎レース自動解剖し、診断タグ・不足属性・収集深度・進化バックログを更新する(PDCA#15)。

規則の正本は PDCA_LOG.md「PDCA#15 事前登録」(+補足)と AI_HANDOVER.md「内部アーキテクチャ仕様」。
- 判定は決定的(同じDB→同じ出力)。DB(race_db.py)だけを読み書きし、**モデルファイル・本番ディレクトリには一切触れない**。
- 自律拡張(新属性仮説)は`evolution_backlog`への起票のみ。昇格は`race_db.promote`の3条件(リーク監査・ガードレール・オーナー承認)が必要。
- ラップ(前後半3F等)は未収集のため、通過順・着順・払戻・人気から導ける範囲の診断(ラップ収集はPDCA#16)。
- バックテスト(過去データ)に対する後付けの診断であり、「毎レース後の自己分析」の機構を検証するための基盤。
使い方: python3 postmortem_analyzer.py [--run] [--selftest]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict, deque

sys.path.insert(0, os.path.dirname(__file__))

import race_db  # noqa: E402

WINDOW = 20          # 同条件の直近確定レース数
ESCALATE_COUNT = 3   # 窓内で同一の不足属性がこの回数以上 → 深度を1段階引き上げ
BACKLOG_COUNT = 5    # 累積件数がこの値以上 → 進化バックログへ起票
FRONT_MAX, BACK_MIN = 0.35, 0.65  # バイアス判定の相対位置(最終コーナー順位/頭数)
P_V3 = 1e-4          # 規則v3: 窓内出現回数の片側二項検定の尾確率がこの値以下のときだけ引き上げ(PDCA#16事前登録の補足)
MARGIN_V2 = 0.15     # 規則v2: 窓内の出現率が基準率をこれ以上上回るときだけ引き上げ(PDCA#16事前登録)

TAG_HIT_EV = "期待値通り的中"
TAG_SILVER = "2着軸的中・3着ヒモ抜け"
TAG_TRAP = "過剰人気トラップ"
TAG_PACE = "展開読み違い"
TAG_BIAS = "バイアス見落とし"
TAG_HIT = "的中あり(単勝・複勝)"
TAG_NONE = "分類不能"
# 不足属性(名称, 要求する収集深度Lv)
TAG_ATTRS = {
    TAG_PACE: [("前後半3F・ペース", 2), ("脚質分布", 2)],
    TAG_BIAS: [("当日馬場バイアス", 2), ("内外トラックバイアス", 3)],
    TAG_TRAP: [("15分前時系列オッズ", 2), ("調教評価", 3)],
    TAG_SILVER: [("騎手コース別2〜3着率", 2), ("三連単2着付け合成オッズ監視", 3)],
    TAG_NONE: [("前後半3F・ペース", 2)],
    TAG_HIT_EV: [], TAG_HIT: [],
}
DEPTH_ITEMS = {  # 収集深度ごとの収集項目(AI_HANDOVER「内部アーキテクチャ仕様」)
    1: ["標準(出馬表・オッズ・馬体重)"],
    2: ["前後半3F", "PCI", "当日馬場バイアス", "騎手コース別2〜3着率", "15分前時系列オッズ"],
    3: ["内外トラックバイアス", "調教評価", "三連単2着付け合成オッズ監視"],
}


def binom_tail(k: int, n: int, p: float) -> float:
    """片側二項検定の尾確率 P(X >= k), X~Binomial(n, p)(厳密な和。nは窓長<=20)。"""
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1))


def passage_rel(passage: str | None, head_count: int | None) -> float | None:
    """最終コーナー通過順位/頭数(小さいほど前)。"""
    if not passage or not head_count:
        return None
    try:
        return int(str(passage).split("-")[-1]) / head_count
    except ValueError:
        return None


def condition_key(race: dict) -> str:
    d = race.get("distance_m") or 0
    band = "≤1400" if d <= 1400 else "1401-1800" if d <= 1800 else "1801-2200" if d <= 2200 else "≥2201"
    surf = {"turf": "芝", "dirt": "ダ"}.get(race.get("surface"), "他")
    return f"{surf}-{band}-{'重賞' if race.get('grade') in ('G1', 'G2', 'G3') else 'その他'}"


def day_bias(conn, race: dict) -> str | None:
    """同日・同場・同馬場の先行レース(2件以上)の3着内の≥60%が前(相対位置≤0.35)なら'前'、後ろ(≥0.65)なら'後'。"""
    rows = conn.execute(
        "SELECT r.race_id, r.head_count, e.passage FROM races r JOIN race_entries e ON e.race_id=r.race_id "
        "WHERE r.race_date=? AND r.basho=? AND r.surface=? AND r.race_no<? AND r.status='settled' AND e.finish_position BETWEEN 1 AND 3",
        (race["race_date"], race["basho"], race["surface"], race["race_no"])).fetchall()
    races = {r["race_id"] for r in rows}
    if len(races) < 2:
        return None
    rels = [passage_rel(r["passage"], r["head_count"]) for r in rows]
    rels = [x for x in rels if x is not None]
    if not rels:
        return None
    if sum(x <= FRONT_MAX for x in rels) / len(rels) >= 0.6:
        return "前"
    if sum(x >= BACK_MIN for x in rels) / len(rels) >= 0.6:
        return "後"
    return None


def analyze(race: dict, entries: list[dict], bets: dict[str, dict], bias: str | None) -> dict:
    """1レースの診断(純関数)。entries: model_prob降順の印・着順等、bets: bet_type→行。"""
    hc = race.get("head_count") or len(entries)
    top = next((e for e in entries if e["ability"] == "S"), None)
    winner = next((e for e in entries if e["finish_position"] == 1), None)
    tags: list[str] = []
    notes: list[str] = []
    if top is None or winner is None:
        tags = [TAG_NONE]
        return {"tags": tags, "missing_attrs": [{"name": n, "level": lv} for n, lv in TAG_ATTRS[TAG_NONE]], "summary": "◎または勝ち馬が不明のため分類不能"}
    t_rel, w_rel = passage_rel(top["passage"], hc), passage_rel(winner["passage"], hc)
    t_fin = top["finish_position"]
    others = sorted((e for e in entries if e["mark"] != "軸" and e["model_prob"] is not None), key=lambda e: (-e["model_prob"], e["umaban"]))
    fixed = next((e for e in entries if e["mark"] == "軸"), None)
    if fixed is not None:  # A=F以外のモデル上位3、C=F以外の上位6
        pool = sorted((e for e in entries if e["umaban"] != fixed["umaban"] and e["model_prob"] is not None), key=lambda e: (-e["model_prob"], e["umaban"]))
        a_set, c_set = {e["umaban"] for e in pool[:3]}, {e["umaban"] for e in pool[:6]}
    bet3 = bets.get("三連単")
    if bet3 and bet3.get("hit") == 1:
        tags.append(TAG_HIT_EV)
        notes.append("三連単の買い目が的中")
    if fixed is not None and fixed["finish_position"] == 2:
        third = next((e for e in entries if e["finish_position"] == 3), None)
        if winner["umaban"] in a_set and third is not None and third["umaban"] not in c_set:
            tags.append(TAG_SILVER)
            notes.append(f"2着軸{fixed['umaban']}番は2着、3着{third['umaban']}番が候補外")
    if top["popularity"] is not None and top["popularity"] <= 3 and isinstance(t_fin, int) and t_fin >= 4:
        tags.append(TAG_TRAP)
        notes.append(f"◎{top['umaban']}番は{top['popularity']}番人気で{t_fin}着")
    if isinstance(t_fin, int) and t_fin >= 4 and t_rel is not None and w_rel is not None:
        if (t_rel <= 0.5 < w_rel) or (w_rel <= 0.5 < t_rel):
            tags.append(TAG_PACE)
            notes.append(f"◎は{'先行' if t_rel <= 0.5 else '差し'}、勝ち馬は{'先行' if w_rel <= 0.5 else '差し'}")
        if bias and ((bias == "前" and t_rel > 0.5 and w_rel <= FRONT_MAX) or (bias == "後" and t_rel <= 0.5 and w_rel >= BACK_MIN)):
            tags.append(TAG_BIAS)
            notes.append(f"当日は{bias}有利の傾向、◎は逆の型で勝ち馬は一致")
    if not tags:
        if any(b.get("hit") == 1 for b in bets.values()):
            tags.append(TAG_HIT)
        else:
            tags.append(TAG_NONE)
    attrs, seen = [], set()
    for t in tags:
        for n, lv in TAG_ATTRS[t]:
            if n not in seen:
                seen.add(n)
                attrs.append({"name": n, "level": lv})
    return {"tags": tags, "missing_attrs": attrs,
            "summary": "、".join(notes) if notes else ("単勝・複勝が的中" if tags == [TAG_HIT] else "既存の情報では敗因を分類できず(ラップ等の追加情報が必要)")}


class PostmortemEngine:
    """確定レースを日付順に処理し、深度台帳・バックログを更新する。DB状態から窓とカウントを復元できる(増分実行可)。"""

    def __init__(self, conn, rule: str = "v1"):
        assert rule in ("v1", "v2", "v3"), rule
        self.conn = conn
        self.rule = rule  # v1: 窓内3回(#15) / v2: 窓内3回かつ基準率+0.15以上 / v3: 窓内3回かつ二項検定の尾確率<=1e-4(#16、因果的な基準率)
        self.windows: dict[str, deque] = defaultdict(lambda: deque(maxlen=WINDOW))
        self.attr_counts: dict[str, int] = defaultdict(int)
        self.attr_tags: dict[str, set] = defaultdict(set)
        rows = conn.execute("SELECT p.race_id, p.tags_json, p.missing_attrs_json, r.surface, r.distance_m, r.grade FROM race_postmortems p "
                            "JOIN races r ON r.race_id=p.race_id ORDER BY r.race_date, r.race_no, r.race_id").fetchall()
        self.total = len(rows)
        for r in rows:
            names = {a["name"] for a in json.loads(r["missing_attrs_json"])}
            self.windows[condition_key(dict(r))].append(names)
            for n in names:
                self.attr_counts[n] += 1
                self.attr_tags[n].update(json.loads(r["tags_json"]))

    def process(self, race_id: str) -> dict:
        conn = self.conn
        race = dict(conn.execute("SELECT * FROM races WHERE race_id=?", (race_id,)).fetchone())
        entries = [dict(e) for e in conn.execute("SELECT * FROM race_entries WHERE race_id=? ORDER BY umaban", (race_id,))]
        bets = {b["bet_type"]: dict(b) for b in conn.execute("SELECT * FROM race_bets_and_results WHERE race_id=?", (race_id,))}
        res = analyze(race, entries, bets, day_bias(conn, race))
        key = condition_key(race)
        before = race_db.get_depth(conn, key)
        names = {a["name"] for a in res["missing_attrs"]}
        # 基準率(v2): 当該レースより前の全確定レースのうち、その属性を不足とした割合(因果的。当該レースは含めない)
        base_before = {n: (self.attr_counts[n] / self.total if self.total else 0.0) for n in names}
        win = self.windows[key]
        win.append(names)
        for n in names:
            self.attr_counts[n] += 1
            self.attr_tags[n].update(res["tags"])
        def window_count(name):
            return sum(n_set_has(s, name) for s in win)
        if self.rule == "v1":
            targets = [a["level"] for a in res["missing_attrs"] if window_count(a["name"]) >= ESCALATE_COUNT]
        elif self.rule == "v2":
            targets = [a["level"] for a in res["missing_attrs"]
                       if window_count(a["name"]) >= ESCALATE_COUNT and window_count(a["name"]) / len(win) - base_before[a["name"]] >= MARGIN_V2]
        else:  # v3: 基準率を[0.01, 0.99]にクリップした二項検定
            targets = [a["level"] for a in res["missing_attrs"]
                       if window_count(a["name"]) >= ESCALATE_COUNT
                       and binom_tail(window_count(a["name"]), len(win), min(0.99, max(0.01, base_before[a["name"]]))) <= P_V3]
        after = before
        if targets and before < max(targets):
            after = before + 1  # 1レースにつき最大1段階
            race_db.set_depth(conn, key, after, f"[{self.rule}]直近{WINDOW}レースで不足属性が{ESCALATE_COUNT}回以上"
                              + ("" if self.rule == "v1" else f"かつ基準率+{MARGIN_V2}以上" if self.rule == "v2" else f"かつ二項検定p<={P_V3:g}") + f"({', '.join(sorted(names))})", race_id)
        conn.execute("UPDATE races SET depth_level=? WHERE race_id=?", (before, race_id))
        conn.execute("INSERT INTO race_postmortems (race_id, tags_json, missing_attrs_json, summary, depth_before, depth_after, created_at) "
                     "VALUES (?,?,?,?,?,?,?) ON CONFLICT(race_id) DO UPDATE SET tags_json=excluded.tags_json, "
                     "missing_attrs_json=excluded.missing_attrs_json, summary=excluded.summary, depth_before=excluded.depth_before, depth_after=excluded.depth_after",
                     (race_id, json.dumps(res["tags"], ensure_ascii=False), json.dumps(res["missing_attrs"], ensure_ascii=False),
                      res["summary"], before, after, race_db._now()))
        race_db.add_note(conn, race_id, "self", f"{'・'.join(res['tags'])}: {res['summary']}")
        for n in names:
            if self.attr_counts[n] >= BACKLOG_COUNT:
                tags = sorted(self.attr_tags[n])
                race_db.upsert_backlog(conn, f"attr:{n}", f"新属性仮説: {n}",
                                       f"「{n}」を収集・特徴量化すると、{'・'.join(tags)}の敗因が減るか。シャドウ検証でリーク監査・外れ値除外ROI改善・ガードレールを通過した場合のみ昇格(本番モデルの重みは直接変更しない)。",
                                       tags, self.attr_counts[n])
        self.total += 1
        return {**res, "depth_before": before, "depth_after": after, "condition_key": key}


def n_set_has(s: set, name: str) -> int:
    return 1 if name in s else 0


def apply_depth_to_upcoming(conn) -> None:
    """出走予定レースのdepth_levelを、条件キーの台帳の現在値へ反映する。"""
    for r in conn.execute("SELECT * FROM races WHERE status='upcoming'").fetchall():
        conn.execute("UPDATE races SET depth_level=? WHERE race_id=?", (race_db.get_depth(conn, condition_key(dict(r))), r["race_id"]))


def run_all(conn, rebuild: bool = True, rule: str = "v1") -> dict:
    """確定レースを日付順に全件解析する。rebuild=Trueは解析結果・深度台帳を作り直す(バックログの状態・承認フラグは保持)。"""
    if rebuild:
        for t in ("race_postmortems", "depth_ledger", "depth_history"):
            conn.execute(f"DELETE FROM {t}")
        conn.execute("DELETE FROM race_notes WHERE kind='self'")
        conn.execute("UPDATE races SET depth_level=1")
    eng = PostmortemEngine(conn, rule)
    done = {r[0] for r in conn.execute("SELECT race_id FROM race_postmortems")}
    n = 0
    for r in conn.execute("SELECT race_id FROM races WHERE status='settled' ORDER BY race_date, race_no, race_id").fetchall():
        if r["race_id"] in done:
            continue
        eng.process(r["race_id"])
        n += 1
    apply_depth_to_upcoming(conn)
    conn.commit()
    return {"processed": n, **race_db.counts(conn)}


def selftest() -> None:
    def ent(u, p, mark, ab, fin, pas, pop=None):
        return {"umaban": u, "model_prob": p, "mark": mark, "ability": ab, "finish_position": fin, "passage": pas, "popularity": pop}
    race = {"race_date": "2025-01-05", "basho": "中山", "race_no": 11, "surface": "turf", "distance_m": 2000, "grade": "G3", "head_count": 10}
    # 過剰人気トラップ+展開読み違い: ◎(1番人気)が先行して8着、勝ち馬は差し
    es = [ent(1, .3, "◎", "S", 8, "2-2", 1), ent(2, .2, "○", "A", 3, "6-6", 2), ent(3, .1, "空", "B", 1, "9-8", 5), ent(4, .05, "空", "C", 2, "5-5", 4)]
    r = analyze(race, es, {"単勝": {"hit": 0}}, None)
    assert TAG_TRAP in r["tags"] and TAG_PACE in r["tags"] and TAG_NONE not in r["tags"], r
    assert {a["name"] for a in r["missing_attrs"]} >= {"15分前時系列オッズ", "前後半3F・ペース", "脚質分布"}
    # バイアス見落とし: 当日は前有利、◎は差しで着外、勝ち馬は前
    es = [ent(1, .3, "◎", "S", 6, "9-9", 3), ent(2, .2, "○", "A", 1, "2-2", 6), ent(3, .1, "空", "B", 2, "3-3", 5)]
    r = analyze(race, es, {}, "前")
    assert TAG_BIAS in r["tags"] and any(a["name"] == "当日馬場バイアス" for a in r["missing_attrs"]), r
    assert TAG_BIAS not in analyze(race, es, {}, None)["tags"] and TAG_BIAS not in analyze(race, es, {}, "後")["tags"]
    # 2着軸的中・3着ヒモ抜け: F=2着、1着はA内、3着はC外
    es = [ent(1, .3, "◎", "S", 1, "2-2", 1), ent(2, .2, "軸", "A", 2, "3-3", 3), ent(3, .15, "▲", "A", 5, "4-4", 2),
          ent(4, .1, "△", "B", 6, "5-5", 4), ent(5, .08, "△", "B", 7, "6-6", 5), ent(6, .06, "空", "B", 8, "7-7", 6),
          ent(7, .05, "空", "C", 9, "8-8", 7), ent(8, .03, "空", "C", 3, "9-9", 8), ent(9, .02, "空", "C", 10, "10-10", 9), ent(10, .01, "空", "C", 4, "1-1", 10)]
    r = analyze({**race, "head_count": 10}, es, {"三連単": {"hit": 0}}, None)
    assert TAG_SILVER in r["tags"], r
    # 3着がC内なら付かない
    es2 = [dict(e) for e in es]
    es2[7]["finish_position"], es2[2]["finish_position"] = 5, 3  # 3着=馬番3(C内)
    assert TAG_SILVER not in analyze(race, es2, {"三連単": {"hit": 0}}, None)["tags"]
    # 期待値通り的中 / 的中あり / 分類不能
    assert analyze(race, es, {"三連単": {"hit": 1}}, None)["tags"][0] == TAG_HIT_EV
    es3 = [ent(1, .5, "◎", "S", 1, "2-2", 1), ent(2, .3, "○", "A", 2, "3-3", 2), ent(3, .2, "▲", "A", 3, "4-4", 3)]
    assert analyze(race, es3, {"単勝": {"hit": 1}}, None)["tags"] == [TAG_HIT]
    es4 = [ent(1, .5, "◎", "S", 5, "2-2", 6), ent(2, .3, "○", "A", 1, "3-3", 2), ent(3, .2, "▲", "A", 3, "4-4", 3)]
    assert analyze(race, es4, {"単勝": {"hit": 0}}, None)["tags"] == [TAG_NONE]
    assert analyze(race, [], {}, None)["tags"] == [TAG_NONE], "◎・勝ち馬が不明でもタグは必ず1つ付く"
    # 競走中止(着順なし)の◎は過剰人気トラップにならない
    es5 = [ent(1, .5, "◎", "S", None, "2-2", 1), ent(2, .3, "○", "A", 1, "3-3", 2)]
    assert TAG_TRAP not in analyze(race, es5, {}, None)["tags"]
    assert passage_rel("3-4-5", 10) == 0.5 and passage_rel(None, 10) is None and passage_rel("x", 10) is None

    # DB統合: 深度引き上げ(3回で+1、1レース1段階、上限3)・バックログ起票(5回)・冪等・決定性
    conn = race_db.connect(":memory:")

    def add_race(i, day, no=11):
        rid = f"T{i:03d}"
        race_db.upsert_race(conn, {"race_id": rid, "race_date": f"2025-02-{day:02d}", "basho": "東京", "race_no": no, "race_name": "T", "grade": None,
                                   "surface": "turf", "distance_m": 1600, "head_count": 6, "status": "settled", "source": "backtest"})
        # 全レース同形: ◎が先行で着外、勝ち馬は差し(展開読み違い→前後半3F・脚質分布が不足)
        race_db.upsert_entries(conn, rid, [
            {"umaban": 1, "model_prob": .4, "mark": "◎", "ability": "S", "finish_position": 5, "passage": "1-1", "popularity": 5},
            {"umaban": 2, "model_prob": .3, "mark": "○", "ability": "A", "finish_position": 1, "passage": "6-6", "popularity": 4},
            {"umaban": 3, "model_prob": .3, "mark": "▲", "ability": "A", "finish_position": 2, "passage": "5-5", "popularity": 3}])
        return rid
    for i in range(1, 9):
        add_race(i, i)
    out1 = run_all(conn)
    pm = {r["race_id"]: r for r in conn.execute("SELECT * FROM race_postmortems ORDER BY race_id")}
    assert len(pm) == 8 and all(json.loads(r["tags_json"]) for r in pm.values()), "確定レースの100%に1つ以上のタグ"
    key = "芝-1401-1800-その他"
    # T001,T002は2回(未満)→据え置き、T003(3回目)で1→2、以後Lv2要求の属性のみなのでLv2のまま(Lv3要求の属性は無い)
    assert [pm[f"T00{i}"]["depth_after"] for i in range(1, 6)] == [1, 1, 2, 2, 2], [pm[f"T00{i}"]["depth_after"] for i in range(1, 6)]
    assert pm["T003"]["depth_before"] == 1 and race_db.get_depth(conn, key) == 2
    assert conn.execute("SELECT COUNT(*) FROM depth_history").fetchone()[0] == 1
    bl = {r["key"]: r for r in conn.execute("SELECT * FROM evolution_backlog")}
    assert set(bl) == {"attr:前後半3F・ペース", "attr:脚質分布"} and all(r["status"] == "proposed" and not r["owner_approved"] for r in bl.values())
    assert min(r["evidence_count"] for r in bl.values()) >= 5
    # 冪等・決定性(再実行で全て同じ)
    snap = lambda: (conn.execute("SELECT race_id, tags_json, missing_attrs_json, depth_before, depth_after FROM race_postmortems ORDER BY race_id").fetchall(),  # noqa: E731
                    conn.execute("SELECT condition_key, depth_level FROM depth_ledger").fetchall())
    a = [[tuple(x) for x in part] for part in snap()]
    run_all(conn)
    assert [[tuple(x) for x in part] for part in snap()] == a, "同じDBなら同じ結果(決定性)"
    assert run_all(conn, rebuild=False)["processed"] == 0, "増分実行で処理済みレースは再処理されない"
    assert conn.execute("SELECT COUNT(*) FROM evolution_backlog").fetchone()[0] == 2, "バックログは重複起票されない"
    # Lv3まで: 要求Lv3の属性(内外トラックバイアス)が3回続くと2→3
    conn2 = race_db.connect(":memory:")
    for i in range(1, 8):
        rid = f"U{i:03d}"
        race_db.upsert_race(conn2, {"race_id": rid, "race_date": f"2025-03-{i:02d}", "basho": "東京", "race_no": 11, "race_name": "U", "grade": "G1",
                                    "surface": "dirt", "distance_m": 1800, "head_count": 3, "status": "settled", "source": "backtest"})
        race_db.upsert_entries(conn2, rid, [{"umaban": 1, "model_prob": .5, "mark": "◎", "ability": "S", "finish_position": 5, "passage": "1-1", "popularity": 1},
                                            {"umaban": 2, "model_prob": .5, "mark": "○", "ability": "A", "finish_position": 1, "passage": "3-3", "popularity": 2}])
    run_all(conn2)
    ds = [r["depth_after"] for r in conn2.execute("SELECT depth_after FROM race_postmortems ORDER BY race_id")]
    assert ds[2] == 2 and max(ds) == 3 and race_db.get_depth(conn2, "ダ-1401-1800-重賞") == 3, ds  # 上限は3
    # 出走予定への反映と、モデル・本番ファイルに触れないこと(このモジュールはDBのみを書く)
    race_db.upsert_race(conn2, {"race_id": "UP1", "race_date": "2026-12-06", "basho": "中京", "race_no": 11, "race_name": "x", "grade": "G1",
                                "surface": "dirt", "distance_m": 1800, "status": "upcoming", "source": "collection"})
    apply_depth_to_upcoming(conn2)
    assert conn2.execute("SELECT depth_level FROM races WHERE race_id='UP1'").fetchone()[0] == 3
    import re
    src = open(__file__, encoding="utf-8").read()
    assert not re.search(r"^\s*(import|from)\s+(race_model|lgb_model|build_features|run_pdca\w*)\b", src, re.M), "モデル・学習モジュールをimportしない"
    # PDCA#16 規則v2: 全レースが同じ不足属性を持つ(基準率=1.0)ならv2は引き上げない(飽和しない)。条件キーだけが突出して多いときに引き上げる
    conn3 = race_db.connect(":memory:")
    def mk(conn, i, key_surface, trap):
        rid = f"V{i:03d}"
        race_db.upsert_race(conn, {"race_id": rid, "race_date": f"2025-04-{(i % 28) + 1:02d}", "basho": "阪神", "race_no": 1 + i % 12, "race_name": "V", "grade": None,
                                    "surface": key_surface, "distance_m": 1600, "head_count": 3, "status": "settled", "source": "backtest"})
        fin = 5 if trap else 1  # trap=◎が人気馬で着外(過剰人気トラップ)、そうでなければ◎が1着(的中)
        race_db.upsert_entries(conn, rid, [{"umaban": 1, "model_prob": .5, "mark": "◎", "ability": "S", "finish_position": fin, "passage": "2-2", "popularity": 1},
                                            {"umaban": 2, "model_prob": .5, "mark": "○", "ability": "A", "finish_position": 1 if trap else 2, "passage": "2-2", "popularity": 2}])
        if not trap:  # ◎が1着=単勝的中(→タグ「的中あり」、不足属性なし)
            race_db.upsert_bet(conn, rid, {"bet_type": "単勝", "combos": [[1]], "points": 1, "stake": 100, "payout": 200, "hit": 1})
    for i in range(30):   # 芝・ダートとも全レースがトラップ → 基準率1.0 → v2は引き上げない(v1は引き上げる)
        mk(conn3, i, "turf" if i % 2 else "dirt", True)
    run_all(conn3, rule="v2")
    assert conn3.execute("SELECT COUNT(*) FROM depth_history").fetchone()[0] == 0, "全レースが同じ状態(基準率と同じ)ならv2は引き上げない"
    run_all(conn3, rule="v1")
    assert conn3.execute("SELECT COUNT(*) FROM depth_history").fetchone()[0] > 0, "v1は同じデータで引き上げる(飽和の再現)"
    conn4 = race_db.connect(":memory:")
    for i in range(60):   # 序盤の芝は的中、ダートだけトラップ → ダートの条件だけ基準率を大きく上回り、v2でも引き上げる
        mk_surface = "turf" if i % 2 else "dirt"
        mk(conn4, i, mk_surface, trap=(mk_surface == "dirt"))
    run_all(conn4, rule="v2")
    keys = {r[0] for r in conn4.execute("SELECT condition_key FROM depth_ledger")}
    assert keys == {"ダ-1401-1800-その他"}, f"突出した条件(ダート)だけが引き上がる: {keys}"
    assert conn4.execute("SELECT reason FROM depth_history").fetchone()[0].startswith("[v2]")
    # PDCA#16 規則v3(二項検定): 尾確率の厳密値と、突出した条件だけが引き上がること
    assert abs(binom_tail(3, 3, 0.5) - 0.125) < 1e-15 and abs(binom_tail(0, 5, 0.3) - 1.0) < 1e-12 and abs(binom_tail(5, 5, 0.3) - 0.3 ** 5) < 1e-15
    assert abs(binom_tail(2, 3, 0.5) - 0.5) < 1e-15, "P(X>=2),n=3,p=.5 = (3+1)/8"
    assert binom_tail(20, 20, 0.34) < 1e-9 and binom_tail(7, 20, 0.34) > 0.1, "基準率並みの窓では有意でない"
    conn5 = race_db.connect(":memory:")
    for i in range(60):
        sf = "turf" if i % 2 else "dirt"
        mk(conn5, i, sf, trap=(sf == "dirt"))
    run_all(conn5, rule="v3")
    assert {r[0] for r in conn5.execute("SELECT condition_key FROM depth_ledger")} == {"ダ-1401-1800-その他"}
    assert conn5.execute("SELECT reason FROM depth_history").fetchone()[0].startswith("[v3]")
    conn6 = race_db.connect(":memory:")
    for i in range(30):   # 全レースが同質なら基準率=窓内率 → v3も引き上げない
        mk(conn6, i, "turf" if i % 2 else "dirt", True)
    run_all(conn6, rule="v3")
    assert conn6.execute("SELECT COUNT(*) FROM depth_history").fetchone()[0] == 0
    print("postmortem_analyzer.py 規則v3OK(二項検定の厳密値・突出条件だけ引き上げ・同質なら引き上げない)")
    print("postmortem_analyzer.py 規則v2OK(同質なら引き上げない・突出条件だけ引き上げ・v1は飽和を再現)")
    print("postmortem_analyzer.py 自己テストOK(各タグ・不足属性・100%タグ付与・深度引き上げ/上限・バックログ冪等・決定性・増分実行)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--run", action="store_true", help="確定レースを全件解析(解析結果を作り直す)")
    ap.add_argument("--rule", choices=["v1", "v2", "v3"], default="v3", help="深度の判定規則: v3=二項検定p<=1e-4(PDCA#16、既定・合格) / v2=基準率+0.15(不合格) / v1=窓内3回のみ(PDCA#15、飽和)")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        sys.exit(0)
    conn = race_db.connect()
    if a.run:
        print(run_all(conn, rule=a.rule))
