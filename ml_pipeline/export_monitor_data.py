#!/usr/bin/env python3
"""export_monitor_data: レース別DB・PDCA_LOG・AI_HANDOVER・収集パイプライン状態から、モニター用スナップショット
`monitor/public/dashboard_data.json` を生成する(PDCA#15)。

- 読むだけ: DB(`race_db.py`)と文書。モデル・本番ディレクトリ(methodology/ data/races/ scripts/)には触れない。
- **未来レースの予想・結果・収支を含めない**(出走予定は予定と収集タイミングのみ)。実戦(本番仮想投資)は未連携と明示し、バックテストと分離する。
- 相棒クロードの稼働状態(agent_status)は、DBの事実(解析件数・深度台帳・バックログ・パイプライン状態)から決定的に作る(乱数・時刻依存の演出なし)。
使い方: python3 export_monitor_data.py [--out PATH] [--selftest]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, str(Path(__file__).resolve().parent / "collection_pipeline"))

import race_db  # noqa: E402
import postmortem_analyzer as pm  # noqa: E402
import collector_depth as cd  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT_DEFAULT = ROOT / "monitor" / "public" / "dashboard_data.json"
GENERATION = 15  # AI Lv = PDCA世代
N_RECENT = 24    # 予想・戦績タブに出す直近レース数
GRADE_RANK = {"G1": 0, "G2": 1, "G3": 2}
DISCLAIMER = ("バックテスト(過去データの検証)。実際の予想・購入ではありません。オッズは確定オッズ、三連単は払戻取得済みのレースのみ精算。"
              "ラップ等は未収集のため自己分析は通過順・着順・人気から導ける範囲です。")

# 進化年表・世代比較は PDCA_LOG.md の記録(検証済みの数値)から。各行は節見出し`## PDCA#N`の存在をexport時に検証する。
CHRONICLE = [
    (4, "市場オフセット残差学習+LightGBM", "全系統不採用(STD比過大)", "x"),
    (8, "オッズ上限(Valid選定)", "全系統不採用", "x"),
    (9, "馬別交互作用特徴量", "全系統不採用", "x"),
    (10, "条件絞り込み 54検定", "採用0件(オッズ乖離は逆効果)", "x"),
    (11, "券種拡張(複勝・ワイド・馬連)", "採用1/18も補正後に有意でなく非推奨。勝ちラベルの欠陥を発見", "!"),
    (12, "ラベル是正(真の1着)", "評価補正幅 平均+24pt(旧評価は楽観的)", "o"),
    (13, "履歴勝率ラベルの是正", "改善なし(対数損失・ROIとも)", "x"),
    (14, "三連単2着固定", "取りやめ(#17で2着予測が市場に及ばず・控除率が高い)。評価は実施せず", "x"),
    (15, "レース別DB・自己分析・モニター", "基盤を構築(本画面)", "o"),
    (16, "4大属性の抽出器・収集深度の自動切替", "抽出器は合格。深度は旧規則が飽和→二項検定の規則で改善", "o"),
    (17, "着順役割別マルチヘッド(2着粘りヘッド)", "2着予測は改善(-0.008)も市場には及ばず・損益に出ず", "!"),
    (18, "2段階展開推論(ペース予測×脚質)", "展開は予測できる(正解率63%、距離・馬場の寄与は未分解)が勝ち馬の予測は改善せず", "x"),
]
SKILLS = {
    "acquired": [("市場オフセット残差学習", "市場確率を土台に差分だけ学ぶ"), ("Valid側のみで条件選定", "Testで選ばない"),
                 ("真の1着ラベル", "ハナ差2着を勝ちにしない"), ("多重比較の補正", "検定数で割り引く"),
                 ("払戻表ベースの券種評価", "実払戻で精算"), ("自己分析タグ", "毎レースの敗因を分類"),
                 ("収集深度の台帳", "条件別Lv.1〜3を管理"),
                 ("as-ofの4属性抽出器", "ラップ・当日バイアス・時系列オッズ・騎手2〜3着率"), ("二項検定つき深度判定", "偶然の変動で深度を上げない"), ("着順役割別ヘッド(2着粘り)", "条件付き2着を専用に学習(改善は小さく市場には及ばず)"), ("ペース区分の事前予測", "出走構成・コース条件から展開を予測(正解率63%、コース条件の寄与は未分解)")],
    "sealed": [("旧勝ちラベル(target_mod)", "2着を勝ち扱いして過大評価"), ("Test側での閾値選定", "楽観バイアス"),
               ("オッズ乖離での絞り込み", "ROIが悪化"), ("単勝EV戦略の本番化", "是正後は人気順を下回る"), ("窓内3回だけの深度判定", "全条件がLv.3に飽和"), ("展開×脚質の交互作用(線形)", "勝ち馬の予測は改善せず")],
}
GENERATIONS = [  # 平均(ROI−基準)、#8は12検定・#10は54検定(Cの#10は算出可能51)・#11は18検定。出典: PDCA_LOG.md
    {"gen": "#8〜#11(旧勝ちラベル)", "n8": "+0.4pt", "n10": "-1.6pt", "n11": "—", "note": "評価が楽観的"},
    {"gen": "#12 系統C(真の1着)", "n8": "-7.2pt", "n10": "-9.2pt", "n11": "+1.1pt", "note": "完全是正"},
    {"gen": "#13 系統D(履歴も真の1着)", "n8": "-8.5pt", "n10": "-16.6pt", "n11": "+0.8pt", "note": "改善なし"},
]


def _pct(a: float, b: float) -> float | None:
    return None if not b else round(a / b, 4)


def _recent_races(conn, n: int) -> list[str]:
    rows = conn.execute("SELECT race_id, race_date, race_no, grade FROM races WHERE status='settled'").fetchall()
    rows.sort(key=lambda r: (r["race_date"], -GRADE_RANK.get(r["grade"], 9), r["race_no"]), reverse=True)
    return [r["race_id"] for r in rows[:n]]


def race_detail(conn, rid: str) -> dict:
    r = dict(conn.execute("SELECT * FROM races WHERE race_id=?", (rid,)).fetchone())
    entries = [dict(e) for e in conn.execute("SELECT * FROM race_entries WHERE race_id=? ORDER BY umaban", (rid,))]
    bets = []
    for b in conn.execute("SELECT * FROM race_bets_and_results WHERE race_id=? ORDER BY id", (rid,)):
        bets.append({"type": b["bet_type"], "combos": json.loads(b["combos_json"]), "points": b["points"], "stake": b["stake"],
                     "payout": b["payout"], "hit": b["hit"], "ev": None if b["ev"] is None else round(b["ev"], 2)})
    p = conn.execute("SELECT * FROM race_postmortems WHERE race_id=?", (rid,)).fetchone()
    notes = [{"kind": n["kind"], "body": n["body"]} for n in conn.execute("SELECT kind, body FROM race_notes WHERE race_id=? ORDER BY id", (rid,))]
    post = None if p is None else {"tags": json.loads(p["tags_json"]), "missing": json.loads(p["missing_attrs_json"]), "summary": p["summary"],
                                   "depth_before": p["depth_before"], "depth_after": p["depth_after"]}
    upcoming = r["status"] == "upcoming"
    return {"race": {k: r[k] for k in ("race_id", "race_date", "post_time", "basho", "race_no", "race_name", "grade", "surface", "distance_m", "head_count", "depth_level", "status", "source")},
            "key": pm.condition_key(r),
            "entries": [] if upcoming else [{k: (round(e[k], 4) if isinstance(e[k], float) and k in ("model_prob", "market_prob") else e[k]) for k in
                                             ("umaban", "draw", "horse_name", "jockey", "odds", "popularity", "model_prob", "mark", "ability", "finish_position", "passage")} for e in entries],
            "bets": [] if upcoming else bets, "postmortem": post, "notes": notes,
            "stage": "upcoming" if upcoming else "backtest",
            "plan": cd.plan_for_race(conn, rid)["items"] if upcoming else None}


def _phases(post_time: str, grade: str | None) -> list[dict]:
    import phase_windows as pw
    pt = datetime.fromisoformat(post_time)
    out = []
    p1, p2, p3 = pw.compute_phase1_window(pt), pw.compute_phase2_windows(pt, grade), pw.compute_phase3_windows(pt)
    out.append({"id": "phase1", "label": "Phase1 事前ベース", "at": p1["primary"].isoformat()})
    out.append({"id": "phase2", "label": "Phase2 枠順・条件確定", "at": p2["primary"].isoformat()})
    for k, lbl in (("3a", "Phase3a 発走60分前"), ("3b", "Phase3b 発走30分前"), ("3c", "Phase3c 発走10分前(確定)")):
        out.append({"id": "phase" + k, "label": lbl, "at": p3[k].isoformat()})
    return out


def pipeline_state(now: datetime | None = None, max_age_min: int = 30) -> dict:
    """収集パイプラインの稼働表示。**ファイルの有無では判定しない**(手元の実行で作られるため)。
    収集DBの取得ログ(fetch_audit)に直近max_age_min分以内の取得があるときだけ「稼働中」。Actionsの有効化状態はここからは分からない。"""
    import sqlite3
    now = now or datetime.now()
    p = Path(__file__).resolve().parent / ".cache" / "collection" / "pipeline_state.db"
    last = None
    if p.exists():
        try:
            con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
            row = con.execute("SELECT MAX(fetched_at) FROM fetch_audit").fetchone()
            con.close()
            last = row[0] if row else None
        except sqlite3.Error:
            last = None
    running = bool(last) and (now - datetime.fromisoformat(last)).total_seconds() <= max_age_min * 60
    return {"collector_running": running, "last_fetch_at": last,
            "label": "稼働中" if running else "待機中(直近の自動取得なし・Actions有効化はオーナー操作)",
            "detail": "ワークフローを有効化すると5分おきに出走登録の発見と収集を行う"}


def build(conn, now: datetime | None = None) -> dict:
    now = now or datetime.now()
    c = race_db.counts(conn)
    bets = conn.execute("SELECT bet_type, COUNT(*) n, SUM(stake) stake, SUM(payout) payout, SUM(hit) hits FROM race_bets_and_results "
                        "WHERE payout IS NOT NULL GROUP BY bet_type").fetchall()
    by_ticket = {b["bet_type"]: {"n": b["n"], "stake": b["stake"], "payout": b["payout"], "profit": b["payout"] - b["stake"],
                                 "roi": _pct(b["payout"], b["stake"]), "hit_rate": _pct(b["hits"], b["n"])} for b in bets}
    stake = sum(v["stake"] for v in by_ticket.values())
    payout = sum(v["payout"] for v in by_ticket.values())
    # 資産推移: 精算済みの買い目を日付順に累積(バックテスト)。日別に集計
    daily = conn.execute("SELECT r.race_date d, SUM(b.stake) s, SUM(b.payout) p FROM race_bets_and_results b JOIN races r ON r.race_id=b.race_id "
                         "WHERE b.payout IS NOT NULL GROUP BY r.race_date ORDER BY r.race_date").fetchall()
    cum, series = 0, []
    for d in daily:
        cum += d["p"] - d["s"]
        series.append({"d": d["d"], "v": cum})
    monthly = conn.execute("SELECT substr(r.race_date,1,7) m, SUM(b.stake) s, SUM(b.payout) p, COUNT(*) n FROM race_bets_and_results b JOIN races r ON r.race_id=b.race_id "
                           "WHERE b.payout IS NOT NULL GROUP BY m ORDER BY m").fetchall()
    by_month = [{"m": m["m"], "stake": m["s"], "payout": m["p"], "profit": m["p"] - m["s"], "roi": _pct(m["p"], m["s"]), "n": m["n"]} for m in monthly]
    up = conn.execute("SELECT * FROM races WHERE status='upcoming' ORDER BY race_date, post_time").fetchall()
    nxt = None
    timeline = []
    for u in up:
        d = dict(u)
        phases = _phases(d["post_time"], d["grade"]) if d.get("post_time") else []
        plan = cd.plan_for_race(conn, d["race_id"])
        item = {"race_id": d["race_id"], "race_date": d["race_date"], "post_time": d["post_time"], "basho": d["basho"], "race_no": d["race_no"],
                "race_name": d["race_name"], "grade": d["grade"], "surface": d["surface"], "distance_m": d["distance_m"],
                "depth_level": d["depth_level"], "key": pm.condition_key(d), "phases": phases, "stage": "upcoming", "plan": plan["items"],
                "note": "出馬表・オッズ公開前のため予想なし(出走登録のみ確認)"}
        timeline.append(item)
        nxt = nxt or item
    recent = _recent_races(conn, N_RECENT)
    details = {rid: race_detail(conn, rid) for rid in recent}
    for t in timeline:
        details[t["race_id"]] = race_detail(conn, t["race_id"])
    # 診断集計
    tag_counts: dict[str, int] = defaultdict(int)
    for r in conn.execute("SELECT tags_json FROM race_postmortems"):
        for t in json.loads(r[0]):
            tag_counts[t] += 1
    backlog = [dict(b) for b in conn.execute("SELECT key, title, hypothesis, source_tags_json, evidence_count, status, leak_audit_passed, guardrail_passed, owner_approved FROM evolution_backlog ORDER BY evidence_count DESC")]
    for b in backlog:
        b["source_tags"] = json.loads(b.pop("source_tags_json"))
    ledger = [dict(r) for r in conn.execute("SELECT condition_key, depth_level FROM depth_ledger ORDER BY condition_key")]
    hist = [dict(r) for r in conn.execute("SELECT condition_key, from_lv, to_lv, reason, race_id, at FROM depth_history ORDER BY id DESC LIMIT 12")]
    latest = None
    for rid in recent:
        d = details[rid]
        if d["race"]["grade"] in GRADE_RANK and d["postmortem"]:
            latest = d
            break
    latest = latest or (details[recent[0]] if recent else None)
    saturated = bool(ledger) and all(x["depth_level"] == 3 for x in ledger)
    rule = (re.match(r"\[(v\d)\]", hist[0]["reason"]).group(1) if hist and re.match(r"\[(v\d)\]", hist[0]["reason"]) else "—")
    pl = pipeline_state(now)
    steps = [
        {"id": "db", "label": "レース別DB", "state": "done", "detail": f"{c['races']}レース・{c['race_entries']}頭を保持"},
        {"id": "postmortem", "label": "自己分析", "state": "done", "detail": f"{c['race_postmortems']}レースを解析、タグ{len(tag_counts)}種"},
        {"id": "collector", "label": "収集パイプライン", "state": "running" if pl["collector_running"] else "waiting", "detail": pl["label"]},
        {"id": "evolution", "label": "進化バックログ", "state": "active", "detail": f"提案{sum(1 for b in backlog if b['status'] == 'proposed')}件(昇格は監査+承認待ち)"},
        {"id": "pdca16", "label": "PDCA#16 4大属性と深度の自動切替", "state": "done", "detail": "抽出器4種と収集計画を実装(深度は二項検定の規則v3)"},
        {"id": "pdca17", "label": "PDCA#17 着順役割別マルチヘッド", "state": "done", "detail": "2着予測は改善(-0.008)も市場には及ばず"},
        {"id": "pdca18", "label": "PDCA#18 2段階展開推論", "state": "done", "detail": "展開は予測できるが勝ち馬の予測は改善せず"},
    ]
    if latest:
        msg = f"{latest['race']['race_name']}を解析したよ。{'・'.join(latest['postmortem']['tags'])}。" if latest["postmortem"] else f"{latest['race']['race_name']}を確認中。"
    else:
        msg = "データを待っているよ。"
    if saturated:
        msg += " ただし深度の引き上げが全条件でLv.3に飽和。しきい値の見直しが必要かも。"
    agent = {"name": "クロード", "role": "AI軍師", "expression": "think" if saturated or backlog else "happy",
             "message": msg, "steps": steps, "progress": round(sum(1 for s in steps if s["state"] == "done") / len(steps), 2),
             "pipeline": pl, "saturation_warning": saturated,
             "last_postmortem": None if not latest or not latest["postmortem"] else {"race": latest["race"]["race_name"], "date": latest["race"]["race_date"],
                                                                                   "tags": latest["postmortem"]["tags"], "summary": latest["postmortem"]["summary"]}}
    chronicle = []
    log = (Path(__file__).resolve().parent / "PDCA_LOG.md").read_text(encoding="utf-8") if (Path(__file__).resolve().parent / "PDCA_LOG.md").exists() else ""
    for n, title, outcome, mark in CHRONICLE:
        chronicle.append({"gen": n, "title": title, "outcome": outcome, "mark": mark, "documented": bool(re.search(rf"^## PDCA#{n}\b|^## PDCA#(\d+)(〜|・|、)?.*#{n}", log, re.M))})
    return {
        "meta": {"generated_at": now.isoformat(timespec="seconds"), "disclaimer": DISCLAIMER, "version": 1},
        "hud": {"ai_level": {"generation": GENERATION, "label": f"Lv.{GENERATION}", "title": "AI軍師クロード"},
                "backtest": {"profit": payout - stake, "roi": _pct(payout, stake), "stake": stake, "payout": payout,
                             "n_bets": sum(v["n"] for v in by_ticket.values()), "period": "2024-06-30〜2025-12-28", "label": "バックテスト"},
                "live": {"status": "未連携", "note": "実戦(本番仮想投資)は data/races 側。モニターへは未連携"},
                "next_race": nxt},
        "agent_status": agent,
        "timeline": timeline,
        "picks": [{"race_id": rid, "stage": "backtest"} for rid in recent],
        "results": [{"race_id": rid, "stage": "backtest"} for rid in recent],
        "bankroll": {"scope": "backtest", "kpi": {"stake": stake, "payout": payout, "profit": payout - stake, "roi": _pct(payout, stake)},
                     "live": {"status": "未連携"}, "series": series, "by_ticket": by_ticket, "by_month": by_month,
                     "note": "三連単は払戻取得済みのレースのみ精算。単勝・複勝は◎1点100円。"},
        "evolution": {"chronicle": chronicle, "skills": {k: [{"name": a, "desc": b} for a, b in v] for k, v in SKILLS.items()},
                      "generations": GENERATIONS, "tag_counts": dict(sorted(tag_counts.items(), key=lambda kv: -kv[1])),
                      "autonomous": {"rule": rule, "backlog": backlog, "depth_ledger": ledger, "depth_history": hist, "saturated": saturated,
                                     "gate": "昇格にはリーク監査・ガードレール通過とオーナー承認が必須(本番モデルの重みは直接変更しない)"}},
        "races": details,
    }


def validate(data: dict) -> list[str]:
    """合格基準3のスキーマ検査。問題の説明を返す(空なら合格)。"""
    errs = []
    for k in ("meta", "hud", "agent_status", "timeline", "picks", "results", "bankroll", "evolution", "races"):
        if k not in data:
            errs.append(f"必須キー欠落: {k}")
    if errs:
        return errs
    for t in data["timeline"]:
        d = data["races"].get(t["race_id"])
        if d is None or d["entries"] or d["bets"] or d["postmortem"] or d["stage"] != "upcoming":
            errs.append(f"未来レースに予想・結果・分析が入っている: {t['race_id']}")
    if data["hud"]["live"]["status"] != "未連携" or data["bankroll"]["live"]["status"] != "未連携":
        errs.append("実戦の未連携表示が無い")
    if data["bankroll"]["scope"] != "backtest" or data["hud"]["backtest"]["label"] != "バックテスト":
        errs.append("バックテストの明示が無い")
    for p in data["picks"] + data["results"]:
        if p["race_id"] not in data["races"]:
            errs.append(f"詳細が無いレース: {p['race_id']}")
    return errs


def write(out: Path, conn=None) -> dict:
    conn = conn or race_db.connect()
    data = build(conn)
    errs = validate(data)
    if errs:
        raise SystemExit("スナップショット検査NG: " + "; ".join(errs))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return {"path": str(out), "bytes": out.stat().st_size, "races": len(data["races"])}


def selftest() -> None:
    conn = race_db.connect(":memory:")
    for i, (d, g) in enumerate((("2025-02-01", "G3"), ("2025-02-08", None))):
        rid = f"S{i}"
        race_db.upsert_race(conn, {"race_id": rid, "race_date": d, "basho": "東京", "race_no": 11, "race_name": f"テスト{i}", "grade": g, "surface": "turf",
                                   "distance_m": 1600, "head_count": 3, "status": "settled", "source": "backtest"})
        race_db.upsert_entries(conn, rid, [{"umaban": u, "horse_name": f"馬{u}", "draw": u, "odds": 2.0 * u, "model_prob": .3, "mark": "◎" if u == 1 else "空",
                                            "ability": "S" if u == 1 else "A", "finish_position": 4 - u, "passage": "1-1", "popularity": u} for u in (1, 2, 3)])
        race_db.upsert_bet(conn, rid, {"bet_type": "単勝", "combos": [[1]], "points": 1, "stake": 100, "payout": 300 if i == 0 else 0, "hit": int(i == 0)})
    race_db.upsert_race(conn, {"race_id": "F1", "race_date": "2026-12-06", "post_time": "2026-12-06T15:40:00", "basho": "中京", "race_no": 11, "race_name": "未来G1", "grade": "G1",
                               "surface": "dirt", "distance_m": 1800, "status": "upcoming", "source": "collection"})
    pm.run_all(conn)
    data = build(conn, now=datetime(2026, 11, 30, 12, 0))
    assert validate(data) == [], validate(data)
    assert data["hud"]["backtest"]["profit"] == 100 and data["hud"]["backtest"]["roi"] == 1.5, data["hud"]["backtest"]
    assert data["hud"]["next_race"]["race_id"] == "F1" and len(data["hud"]["next_race"]["phases"]) == 5
    assert data["races"]["F1"]["entries"] == [] and data["races"]["F1"]["bets"] == [] and data["races"]["F1"]["postmortem"] is None, "未来レースに結果・予想なし"
    assert data["picks"][0]["race_id"] == "S1" and all(p["stage"] == "backtest" for p in data["picks"]), "新しい順・バックテスト明示"
    assert data["bankroll"]["series"][0]["v"] == 200 and data["bankroll"]["series"][1]["v"] == 100, data["bankroll"]["series"]
    assert data["agent_status"]["expression"] in ("think", "happy") and 0 <= data["agent_status"]["progress"] <= 1
    assert json.loads(json.dumps(data, ensure_ascii=False)) == data
    # 稼働表示: 取得ログが直近でなければ待機中(ファイルの有無で稼働と言わない)
    st = pipeline_state(datetime(2099, 1, 1))
    assert st["collector_running"] is False and "待機中" in st["label"], st
    # 検査が不正を検出する(未来レースに結果を入れたら落ちる)
    bad = json.loads(json.dumps(data))
    bad["races"]["F1"]["bets"] = [{"type": "単勝"}]
    assert validate(bad) and validate({"meta": {}})
    # 再現性: 同じDB・同じ時刻なら同一出力
    assert build(conn, now=datetime(2026, 11, 30, 12, 0)) == data
    print("export_monitor_data.py 自己テストOK(スキーマ・未来レースに結果なし・実戦未連携・バックテスト明示・資産推移・決定性)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        sys.exit(0)
    print(write(Path(a.out)))
