#!/usr/bin/env python3
"""export-monitor-data: race_db.py・PDCA_LOG.md・AI_HANDOVER.mdから
monitor/public/dashboard_data.json を生成する(PDCA#15)。

設計方針(PDCA_LOG.md PDCA#15事前登録を参照):
- 本番ディレクトリ(methodology/ data/races/ scripts/)は読み取りのみ。
- 数値(ROI・投資額等)はscripts/compute_backtest_stats.pyの関数で再計算する(暗算しない)。
- 未確定・未取得の項目はダミー値で埋めず、null または "scheduled"/"unknown" を出力する。
- ml_pipeline側のPDCAバックテスト数値(PDCA_LOG.mdの表)は再計算せず、「ログに記載された値を
  そのまま転記(再計算はしていない)」ことを明示して転記するだけに留める(実戦データと混同しない)。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ML_ROOT = Path(__file__).resolve().parent
OUTPUT_PATH = ML_ROOT.parent / "monitor" / "public" / "dashboard_data.json"

sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(ML_ROOT))
import compute_backtest_stats as bts  # noqa: E402
import race_db  # noqa: E402
from alpha_factory.monitor_summary import from_environment as alpha_monitor_summary  # noqa: E402

sys.path.insert(0, str(ML_ROOT / "collection_pipeline"))
import config as cp_config  # noqa: E402 (JST統一のnow_jst()を再利用、leak-reviewer指摘対応)

PDCA_LOG_PATH = ML_ROOT / "PDCA_LOG.md"
AI_HANDOVER_PATH = ML_ROOT / "AI_HANDOVER.md"


# ── PDCAログ解析(Tab5 進化) ──

_PDCA_HEADING_RE = re.compile(r"^## (.+)$", re.MULTILINE)
_RESULT_MARKER_RE = re.compile(r"^###\s*PDCA#(\d+)\s*結果", re.MULTILINE)
_ADOPT_COUNT_RE = re.compile(r"採用True[^\d]{0,12}(\d+)\s*[/／]\s*(\d+)")
# 太字(**...**)で強調された結論行を最優先の判定根拠にする(leak-reviewer指摘対応、2026-12-01修正)。
# ルール説明文中の素の「不採用」「adopt=True」(事前登録セクションの採否基準の説明等)を
# 誤って結果と解釈しないよう、太字強調の結論表現を優先し、素の「不採用」はフォールバックに留める。
_BOLD_ADOPT_FALSE_RE = re.compile(
    r"\*\*[^\n*]{0,40}(?:不採用|推奨しない|優位性[^\n*]{0,8}(?:確認できな|示さな)|生まなかった)[^\n*]{0,40}\*\*"
)
_BOLD_ADOPT_TRUE_RE = re.compile(r"\*\*[^\n*]{0,24}採用(?:する|を推奨)[^\n*]{0,24}\*\*")
# フォールバック(太字が無いが「不採用」等が明記されているケース、例: PDCA#12)。
_PLAIN_ADOPT_FALSE_RE = re.compile(r"採否は(?:全て)?不採用|不採用(?:とする|と判定)|統計的優位性は確認できない")
_PDCA_NUM_RE = re.compile(r"PDCA#(\d+)")
_ROI_PCT_RE = re.compile(r"ROI[:\s]*([\d.]+)%")


def _judge_text(scan_text: str) -> str | None:
    """テキストから採否バッジを判定する(判定不能ならNone)。件数(「採用True 1/18件」等)は、
    多重比較補正等で結論が「不採用」になる実例(PDCA#11)があるため判定に使わない。"""
    if _BOLD_ADOPT_TRUE_RE.search(scan_text):
        return "採用"
    if _BOLD_ADOPT_FALSE_RE.search(scan_text) or _PLAIN_ADOPT_FALSE_RE.search(scan_text):
        return "不採用"
    return None


def _collect_result_segments_by_number(log_text: str) -> dict[int, str]:
    """ログ全体から`### PDCA#N 結果`見出しを探し、その見出し直後から次の境界
    (**別の番号の**`### PDCA#M 結果`見出し、または次の`## `見出し)までをPDCA番号Nに紐付けて返す
    (leak-reviewer指摘対応、2026-12-01修正: 結果見出しは、追記されたカード(見出し単位)とは
    別の番号を指すことがあるため(例: PDCA#13の結果がPDCA#14カードの本文内に追記されている)、
    見出し単位ではなくPDCA番号単位で紐付け直す)。
    同じ番号に続く「### 考察」「### 次の改善案」等の汎用小見出しは境界にしない(PDCA#11の
    実例: 結論(「運用・本番への組み込みは推奨しない」)が「### 考察」節の中にあり、
    汎用小見出しで切ってしまうと結論文を取り落とすため)。
    """
    result_markers = list(_RESULT_MARKER_RE.finditer(log_text))
    heading_positions = [m.start() for m in _PDCA_HEADING_RE.finditer(log_text)]
    out: dict[int, str] = {}
    for i, rm in enumerate(result_markers):
        num = int(rm.group(1))
        other_number_markers = [m.start() for m in result_markers[i + 1:] if int(m.group(1)) != num]
        end = min([p for p in other_number_markers + heading_positions if p > rm.start()] + [len(log_text)])
        out.setdefault(num, "")
        out[num] += log_text[rm.start():end]
    return out


def parse_pdca_generations(log_text: str) -> list[dict]:
    """PDCA_LOG.mdの`^## `見出し単位を1世代カードとして返す。
    判定バッジ・抽出可能な指標(採用True件数・ROI%等)は本文の正規表現検索のみで決める
    (要約・解釈の創作はしない。抽出できない項目はnull)。
    """
    headings = list(_PDCA_HEADING_RE.finditer(log_text))
    result_by_number = _collect_result_segments_by_number(log_text)
    cards = []
    for i, m in enumerate(headings):
        heading = m.group(1).strip()
        start = m.end()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(log_text)
        body = log_text[start:end].strip()
        excerpt = next((ln.strip("*- ").strip() for ln in body.splitlines() if ln.strip()), "")
        pdca_nums = sorted(set(int(n) for n in _PDCA_NUM_RE.findall(heading)))

        # 判定・指標抽出に使うテキスト: 自分のPDCA番号に紐付く結果見出し(ログ全体から番号で
        # 突合、見出み単位の位置に依存しない)があればそれを使い、無ければ自分の本文を使う。
        own_results = "\n".join(result_by_number[n] for n in pdca_nums if n in result_by_number)
        if "事前登録" in heading:
            judgment = _judge_text(own_results) if own_results else None
            judgment = judgment or "事前登録(検証中)"
            # leak-reviewer指摘(2026-12-01): own_resultsが空の場合にbody全体へフォールバックすると、
            # 本文に物理的に混入している「他番号の結果」(例: #14カード内の#13結果)を指標抽出に
            # 使ってしまう。自分の番号の結果が無ければ指標もnullのままにする(bodyへは広げない)。
            scan_text = own_results
        else:
            scan_text = body
            judgment = _judge_text(scan_text)
            if judgment is None:
                judgment = "定義修正" if re.search(r"正規化|是正|補足|訂正", heading) else "記録のみ"

        adopt_m = _ADOPT_COUNT_RE.search(scan_text)
        roi_m = _ROI_PCT_RE.search(scan_text)
        cards.append({
            "heading": heading,
            "pdca_numbers": pdca_nums,
            "judgment": judgment,
            "excerpt": excerpt[:240],
            "metrics": {
                "adopted_true": int(adopt_m.group(1)) if adopt_m else None,
                "tests_total": int(adopt_m.group(2)) if adopt_m else None,
                "first_roi_pct_mentioned": float(roi_m.group(1)) if roi_m else None,
            },
        })
    return cards


_SEALED_ITEM_RE = re.compile(
    r"^\d+\.\s+\*\*(.+?)\*\*[^:：\n]*[:：]\s*(.+?)(?=\n\d+\.\s+\*\*|\n## |\Z)", re.MULTILINE | re.DOTALL
)


def parse_sealed_skills(ai_handover_text: str) -> list[dict]:
    """AI_HANDOVER.mdの「既知のバグ・教訓」節を Sealed(封印)スキールとしてそのまま転記する
    (要約・創作はしない、出典行番号を明記)。"""
    m = re.search(r"^## 既知のバグ・教訓.*?\n(.+?)(?=\n## )", ai_handover_text, re.MULTILINE | re.DOTALL)
    if not m:
        return []
    section = m.group(1)
    out = []
    for item_m in _SEALED_ITEM_RE.finditer(section):
        title, desc = item_m.groups()
        text = re.sub(r"\s+", " ", desc).strip()
        out.append({"title": title.strip(), "description": text[:200], "source": "AI_HANDOVER.md 既知のバグ・教訓"})
    return out


ACTIVE_SKILLS = [
    {
        "title": "市場オフセット残差学習",
        "description": "市場内包確率のlogitを学習しないオフセットとして与え、モデルは市場確率からのズレのみを学習する。",
        "source": "ml_pipeline/race_model.py train_race_model_with_offset / AI_HANDOVER.md モデル節",
    },
    {
        "title": "EV閾値方式の買い目選定(argmaxは使わない)",
        "description": "期待値(EV)が閾値を超えた馬のみ賭ける。市場の勝ち馬最有力(argmax)をそのまま買う方式は採用していない。",
        "source": "ml_pipeline/ev_sharpe_simulator.py generate_bets_at_threshold",
    },
    {
        "title": "5条件ガードレール(evaluate_pdca_adoption)",
        "description": "外れ値除外ROI改善・シャープレシオ改善・ブートストラップ信頼区間・キャリブレーション誤差上限・"
                       "STD比上限(2.0倍)の全てを満たさないと不採用。ウィナーズカース対策。",
        "source": "ml_pipeline/ev_sharpe_simulator.py evaluate_pdca_adoption",
    },
    {
        "title": "Valid側のみでの閾値選定(--cache-preds経路)",
        "description": "shrinkage・EV閾値・オッズ上限は各ウォークフォワード窓のTrain内側Validのみで選定し、Testでは選び直さない。",
        "source": "ml_pipeline/run_pdca4.py --cache-preds(PDCA#8以降の基準経路)",
    },
]


def parse_todo_list(ai_handover_text: str) -> list[str]:
    m = re.search(r"^## 次にやるべきこと.*?\n(.+)", ai_handover_text, re.MULTILINE | re.DOTALL)
    if not m:
        return []
    items = re.findall(r"^\d+\.\s+\*\*(.+?)\*\*", m.group(1), re.MULTILINE)
    return items


# ── 実戦収支(data/stats/、scripts/compute_backtest_stats.py経由で再計算) ──

def compute_bankroll(bets: list[dict], favorites: list[dict]) -> dict:
    if not bets:
        return {
            "status": "データなし", "total_stake": 0, "total_payout": 0, "net_profit": 0,
            "roi_pct": None, "hit_rate_pct": None, "max_drawdown": 0, "n_races": 0,
            "baseline_diff": None, "chart_series": [], "by_bet_type": [], "by_month": [],
        }
    total_stake = sum(b["stake"] for b in bets)
    total_payout = sum(b["payout"] for b in bets)
    hits = sum(1 for b in bets if b["payout"] > b["stake"])
    stake_bets = [b for b in bets if b["stake"] > 0]

    chart_series = []
    cum = 0
    for b in sorted(bets, key=lambda x: x["date"]):
        cum += b["payout"] - b["stake"]
        chart_series.append({"date": b["date"], "race_name": b["race_name"], "cumulative_profit": cum})

    by_type: dict[str, list[dict]] = {}
    for b in bets:
        by_type.setdefault(b.get("bet_type") or "不明", []).append(b)
    by_bet_type = [
        {"bet_type": k, "n": len(v), "stake": sum(x["stake"] for x in v), "payout": sum(x["payout"] for x in v),
         "roi_pct": round(bts.roi(v) * 100, 1)}
        for k, v in by_type.items()
    ]

    by_month_map: dict[str, list[dict]] = {}
    for b in bets:
        ym = b["date"][:7]
        by_month_map.setdefault(ym, []).append(b)
    by_month = [
        {"month": k, "n": len(v), "roi_pct": round(bts.roi(v) * 100, 1)}
        for k, v in sorted(by_month_map.items())
    ]

    baseline_diff = None
    if favorites:
        pair = bts.paired_diff_confidence_interval(stake_bets, favorites)
        baseline_diff = {
            "n_paired": pair["n"],
            "mean_diff_pct": round(pair["mean_diff"] * 100, 1),
            "ci_low_pct": round(pair["ci_low"] * 100, 1) if pair["ci_low"] is not None else None,
            "ci_high_pct": round(pair["ci_high"] * 100, 1) if pair["ci_high"] is not None else None,
            "reliable": pair["reliable"],
            "tier": bts.determine_tier(pair["n"], pair["ci_low"], pair["ci_high"]),
        }

    return {
        "status": "集計中(判定日2027-04-30まで)",
        "total_stake": total_stake,
        "total_payout": total_payout,
        "net_profit": total_payout - total_stake,
        "roi_pct": round(bts.roi(bets) * 100, 1),
        "roi_excluding_max_payout_pct": round(bts.roi_excluding_max_payout(bets) * 100, 1),
        "hit_rate_pct": round(100 * hits / len(bets), 1),
        "max_drawdown": bts.max_drawdown(sorted(bets, key=lambda x: x["date"])),
        "n_races": len(set(b["race_id"] for b in bets)),
        "baseline_diff": baseline_diff,
        "chart_series": chart_series,
        "by_bet_type": by_bet_type,
        "by_month": by_month,
    }


def backtest_reference_note() -> dict:
    """ml_pipeline側のPDCAバックテスト数値は再計算せず、転記のみであることを明示する。"""
    return {
        "label": "検証値(ml_pipeline PDCAバックテスト、仮想投資の実戦成績ではない)",
        "note": "PDCA#4〜#14はいずれも市場に対する統計的優位性を確認できず不採用(adopt=False)。"
                "数値はPDCA_LOG.mdに記載済みの値をそのまま転記し、本スクリプトでは再計算していない。",
        "source": "ml_pipeline/PDCA_LOG.md",
    }


# ── 相棒AIキャラ「クロード」のagent_status ──

_STATUS_MESSAGES = {
    "collecting": "{race}の枠順・オッズを偵察中だ。発走までもう少し待っててくれ。",
    "predicting": "{race}、最終追い切り中…的確な一手を練っている。",
    "ready": "準備完了。次は{race}、{post_time}発走を待つ。",
    "pdca_running": "新しい仮説(PDCA#{num})を検証中。結果が出たら報告する。",
    "result_hit": "{race}で的中だ！積み上げていくぞ。",
    "result_near_miss": "{race}は僅差で逃した…次に活かす。",
    "idle": "待機中。次の重賞までログを整理しておく。",
}


def compute_agent_status(races: list[dict], generations: list[dict], now: datetime) -> dict:
    # 1) 進行中のレースがあれば最優先
    upcoming = [r for r in races if r["final_status"] != "settled"]
    for r in sorted(upcoming, key=lambda x: x["post_time"] or "9999"):
        steps = r["timeline"]
        in_progress = next((s for s in steps if s["status"] == "in_progress"), None)
        if in_progress is None:
            continue
        done_n = sum(1 for s in steps if s["status"] == "done")
        progress_pct = round(100 * done_n / len(steps))
        if in_progress["step"] == "scouting":
            status = "collecting"
        elif in_progress["step"] in ("final_workout", "bet_lock"):
            status = "predicting"
        else:
            status = "ready"
        msg = _STATUS_MESSAGES[status].format(race=r["race_name"], post_time=r["post_time"] or "未定")
        return {
            "status": status, "message": msg, "progress_percent": progress_pct,
            "next_at": in_progress["scheduled_at"], "focus_race_id": r["race_id"],
        }

    # 2) 直近に精算されたレースがあれば的中/僅差コメント
    settled = sorted([r for r in races if r["final_status"] == "settled"], key=lambda x: x["post_time"] or "")
    if settled:
        last = settled[-1]
        bets = [b for b in last["bets_and_results"] if b["source"] == "production"]
        if bets:
            hit = any(b["hit"] for b in bets)
            status = "result_hit" if hit else "result_near_miss"
            return {
                "status": status, "message": _STATUS_MESSAGES[status].format(race=last["race_name"]),
                "progress_percent": 100, "next_at": None, "focus_race_id": last["race_id"],
            }

    # 3) 最新PDCA世代が「事前登録(検証中)」なら研究中ステータス
    if generations:
        latest = generations[-1]
        if latest["judgment"] == "事前登録(検証中)" and latest["pdca_numbers"]:
            num = latest["pdca_numbers"][-1]
            return {
                "status": "pdca_running",
                "message": _STATUS_MESSAGES["pdca_running"].format(num=num),
                "progress_percent": None, "next_at": None, "focus_race_id": None,
            }

    # 4) 次の対象レースが控えている(全ステップ未着手)
    if upcoming:
        nxt = min(upcoming, key=lambda x: x["post_time"] or "9999")
        return {
            "status": "ready",
            "message": _STATUS_MESSAGES["ready"].format(race=nxt["race_name"], post_time=nxt["post_time"] or "未定"),
            "progress_percent": round(100 * sum(1 for s in nxt["timeline"] if s["status"] == "done") / len(nxt["timeline"])),
            "next_at": nxt["post_time"], "focus_race_id": nxt["race_id"],
        }

    return {"status": "idle", "message": _STATUS_MESSAGES["idle"], "progress_percent": None,
            "next_at": None, "focus_race_id": None}


# ── パイプライン健全性(GitHub Actions、取得失敗時は"unknown") ──

def fetch_pipeline_health() -> dict:
    try:
        out = subprocess.run(
            ["gh", "api", "repos/RYOkeiba/keiba/actions/workflows/ml_pipeline_collection.yml/runs",
             "-X", "GET", "-f", "per_page=1"],
            capture_output=True, text=True, timeout=20, check=True,
        )
        data = json.loads(out.stdout)
        runs = data.get("workflow_runs") or []
        if not runs:
            return {"status": "unknown", "last_run_at": None, "last_conclusion": None}
        run = runs[0]
        return {"status": "ok", "last_run_at": run["created_at"], "last_conclusion": run["conclusion"],
                "html_url": run.get("html_url")}
    except Exception:  # noqa: BLE001
        return {"status": "unknown", "last_run_at": None, "last_conclusion": None}


# ── HUD ──

def compute_hud(races: list[dict], bankroll: dict, generations: list[dict], now: datetime) -> dict:
    latest_num = max((n for g in generations for n in g["pdca_numbers"]), default=None)
    upcoming = sorted([r for r in races if r["final_status"] != "settled" and r["post_time"]],
                       key=lambda x: x["post_time"])
    next_race = None
    if upcoming:
        nxt = upcoming[0]
        post_dt = datetime.fromisoformat(nxt["post_time"])
        countdown_sec = max(0, int((post_dt - now).total_seconds()))
        done_n = sum(1 for s in nxt["timeline"] if s["status"] == "done")
        cur_step = next((s for s in nxt["timeline"] if s["status"] != "done"), nxt["timeline"][-1])
        next_race = {
            "race_id": nxt["race_id"], "race_name": nxt["race_name"], "post_time": nxt["post_time"],
            "countdown_seconds": countdown_sec, "current_phase_label": cur_step["label"],
        }
    settled = [r for r in races if r["final_status"] == "settled"]
    recent_settled = sorted(settled, key=lambda x: x["post_time"] or "")[-3:]
    recent_hits = [any(b["hit"] for b in r["bets_and_results"] if b["source"] == "production") for r in recent_settled]
    if not recent_hits:
        condition = "データ不足"
    else:
        hit_ratio = sum(recent_hits) / len(recent_hits)
        condition = "絶好調" if hit_ratio >= 0.67 else ("好調" if hit_ratio >= 0.34 else "不調")
    return {
        "ai_level": f"PDCA#{latest_num}" if latest_num else "不明",
        "condition_badge": condition,
        "total_profit": bankroll["net_profit"],
        "roi_pct": bankroll["roi_pct"],
        "next_race": next_race,
    }


def main(online: bool = False) -> dict:
    # JST統一(leak-reviewer指摘、2026-12-01修正): post_timeはJST naive値のため比較基準もJSTに揃える。
    now = cp_config.now_jst()
    conn = race_db.connect()
    race_db.sync_all(conn, fetch_future_shutuba=online, now=now)
    races = race_db.fetch_all_races(conn)
    conn.close()

    bets = race_db.load_jsonl(REPO_ROOT / "data" / "stats" / "bets_ledger.jsonl")
    favorites = race_db.load_jsonl(REPO_ROOT / "data" / "stats" / "favorite_ledger.jsonl")
    bankroll = compute_bankroll(bets, favorites)
    bankroll["backtest_reference"] = backtest_reference_note()

    pdca_log_text = PDCA_LOG_PATH.read_text(encoding="utf-8")
    ai_handover_text = AI_HANDOVER_PATH.read_text(encoding="utf-8")
    generations = parse_pdca_generations(pdca_log_text)
    evolution = {
        "generations": generations,
        "active_skills": ACTIVE_SKILLS,
        "sealed_skills": parse_sealed_skills(ai_handover_text),
        "todo": parse_todo_list(ai_handover_text),
    }

    hud = compute_hud(races, bankroll, generations, now)
    agent_status = compute_agent_status(races, generations, now)
    pipeline_health = fetch_pipeline_health() if online else {"status": "unknown", "last_run_at": None,
                                                                "last_conclusion": None,
                                                                "note": "offlineモードのため未取得"}

    picks = [r for r in races if r["final_status"] != "settled"]
    results = [r for r in races if r["final_status"] == "settled"]

    dashboard = {
        "generated_at": now.isoformat(),
        "hud": hud,
        "agent_status": agent_status,
        "timeline": {"races": races, "pipeline_health": pipeline_health},
        "picks": picks,
        "results": results,
        "bankroll": bankroll,
        "evolution": evolution,
        "alpha_factory": alpha_monitor_summary(),
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(dashboard, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return dashboard


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        # ── 自己テスト(ネットワーク不使用、関数単位) ──
        log_fixture = (
            # 実際の誤分類バグ(leak-reviewer発見、2026-12-01)を再現する事前登録カード:
            # 本文の採否基準の「説明文」に素の「不採用」「adopt=True」という語が出てくるが、
            # これは結果ではないため「事前登録(検証中)」のまま判定されるべき。
            "## PDCA#97 事前登録(確定)\n\n"
            "位置づけ: PDCA#4〜#96の検証ロジック・採否(全て不採用)には影響しない。\n"
            "採用には(1) evaluate_pdca_adoptionがadopt=Trueであること、を満たす必要がある。\n\n"
            "## PDCA#98 事前登録(確定、後から結果が同カードへ追記される運用を再現)\n\n"
            "仮説: テスト用。\n\n"
            "### PDCA#98 結果: 不採用\n\n"
            "結果: 採用True 1/18件。ROI: 82.9%。**H2(採否は不変、全て不採用)は支持**。\n\n"
            "## PDCA#99(結果)\n\n"
            "結果: 採用True 1/18件。ROI: 82.9%。**不採用**とする。\n\n"
            # 実例(PDCA#11)の再現: 表セル「**True**」や「採用True 1/18」という素の件数表記が
            # あっても、結論文が太字で「推奨しない」なら不採用と判定すべき(件数だけでは採用にしない)。
            "## PDCA#100(結果)\n\n"
            "| 条件 | 採用 |\n|---|---|\n| A | **True** |\n\n"
            "採用True 1/18、ROI>100%は0/18。**運用・本番への組み込みは推奨しない**。\n\n"
            # 実例(PDCA#13→#14)の再現: #101の結果が、後発の#102の見出しブロック内に追記される。
            # #101カードは(自身の本文に結果が無くても)結果を正しく拾って「不採用」、
            # #102カードは(#101の結果が自分の本文に混ざっていても)それを拾わず「事前登録(検証中)」。
            "## PDCA#101 事前登録(確定)\n\n"
            "仮説: テスト用(結果は後発の#102カード内に追記される)。\n\n"
            "## PDCA#102 事前登録(確定)\n\n"
            "仮説: テスト用。\n\n"
            "### PDCA#101 結果(2026-12-01)\n\n"
            "**不採用**。市場に対する優位性は確認できなかった。\n\n"
            # 太字が無い素の結論文のフォールバック(PDCA#12の実例の再現)。
            "## PDCA#103 事前登録(確定)\n\n"
            "仮説: テスト用。\n\n"
            "### PDCA#103 結果(2026-12-01)\n\n"
            "統計的優位性は確認できない。採否は全て不採用。\n"
        )
        gens = parse_pdca_generations(log_fixture)
        assert len(gens) == 7, gens
        assert gens[0]["judgment"] == "事前登録(検証中)", gens[0]
        assert gens[1]["judgment"] == "不採用", gens[1]
        assert gens[2]["judgment"] == "不採用", gens[2]
        assert gens[3]["judgment"] == "不採用", gens[3]  # 件数>0だが太字結論は「推奨しない」(PDCA#11実例の再現)
        assert gens[4]["judgment"] == "不採用", gens[4]  # #101: 結果は後発の#102カード内にあるが番号で正しく紐付く
        assert gens[5]["judgment"] == "事前登録(検証中)", gens[5]  # #102: 自分の結果は無い(#101の結果に引っ張られない)
        assert gens[6]["judgment"] == "不採用", gens[6]  # #103: 太字なしの素の結論文フォールバック
        assert gens[1]["metrics"]["adopted_true"] == 1 and gens[1]["metrics"]["tests_total"] == 18, gens[1]
        assert gens[1]["metrics"]["first_roi_pct_mentioned"] == 82.9, gens[1]
        print("parse_pdca_generations: 見出し分割・判定バッジ・指標抽出を確認")

        handover_fixture = (
            "## 既知のバグ・教訓(繰り返さないこと)\n\n"
            "1. **テストバグA**: 説明文その1。\n"
            "   続きの行。\n"
            "2. **テストバグB**: 説明文その2。\n\n"
            "## 次の節\n"
        )
        sealed = parse_sealed_skills(handover_fixture)
        assert len(sealed) == 2, sealed
        assert sealed[0]["title"] == "テストバグA", sealed[0]
        print("parse_sealed_skills: 既知のバグ・教訓を番号単位で抽出")

        todo_fixture = "## 次にやるべきこと(更新)\n\n1. **項目A**: 詳細。\n2. **項目B**: 詳細。\n"
        todo = parse_todo_list(todo_fixture)
        assert todo == ["項目A", "項目B"], todo
        print("parse_todo_list: 次にやるべきことの項目名を抽出")

        bets_fixture = [
            {"race_id": "r1", "race_name": "テストレース1", "date": "2026-11-01", "stake": 5000, "payout": 12500,
             "bet_type": "単勝"},
            {"race_id": "r2", "race_name": "テストレース2", "date": "2026-11-08", "stake": 5000, "payout": 0,
             "bet_type": "単勝"},
        ]
        fav_fixture = [
            {"race_id": "r1", "stake": 5000, "payout": 0},
            {"race_id": "r2", "stake": 5000, "payout": 0},
        ]
        bankroll = compute_bankroll(bets_fixture, fav_fixture)
        assert bankroll["total_stake"] == 10000 and bankroll["total_payout"] == 12500, bankroll
        assert bankroll["net_profit"] == 2500, bankroll
        assert bankroll["roi_pct"] == 125.0, bankroll
        assert bankroll["hit_rate_pct"] == 50.0, bankroll
        assert bankroll["baseline_diff"]["n_paired"] == 2, bankroll["baseline_diff"]
        print("compute_bankroll: ROI・純損益・的中率・ベースライン比較(scripts/compute_backtest_stats.py経由)を確認")

        empty_bankroll = compute_bankroll([], [])
        assert empty_bankroll["status"] == "データなし" and empty_bankroll["roi_pct"] is None
        print("compute_bankroll(空データ): ダミー値で埋めず「データなし」/nullを返すことを確認")

        print("export_monitor_data.py 自己テストすべてOK")
    else:
        online_flag = "--online" in sys.argv
        result = main(online=online_flag)
        print(f"書き出し完了: {OUTPUT_PATH} (races={len(result['timeline']['races'])}, "
              f"picks={len(result['picks'])}, results={len(result['results'])})")
