#!/usr/bin/env python3
"""馬券戦略のバックテスト（仮想購入のみ。実際の馬券購入は対象外）。

- 同一レース・同一の予想印・同一時点の情報で、全戦略を比較する。印は確率モデルの上位5頭（市場印＝代理）。
- 較正 α・割引 λ は、各ウォークフォワード窓の学習期間だけで当てはめる（評価期間の結果は参照しない）。
- 発走前の情報として使うのは確定単勝オッズ由来の勝率のみ（※確定オッズの取得時刻は未検証。T-026 と同じ仮定）。
  確定払戻は精算専用で、配分・期待値には使わない。組合せの発走前オッズは無いため、期待値は単勝由来の推定（probability.py 参照）。
- 払戻が取れなかったレースは除外し、件数を記録する（推測で補わない）。
- 見送りなし: 全レースで必ず購入。1レース上限10,000円。総運用資金（初期20万円）とレース予算は区別。
使い方: python3 betting/backtest.py --races <historical_races.json> [--payouts <payouts_full.json>] [--out <dir>]
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from datetime import date, datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from betting import probability as pr  # noqa: E402
from betting import strategies as st  # noqa: E402
from betting.tickets import BUDGET, settle  # noqa: E402
from time_series_split import parse_date, walk_forward_windows  # noqa: E402

BANKROLL0 = 200_000  # 総運用資金の初期値（レース上限の20倍）。ケリーの総額は戦略ごとの運用資金（初期値＋累積損益）で決める
ALPHA_GRID = [round(0.70 + 0.05 * i, 2) for i in range(13)]  # 0.70 … 1.30
LAMBDA_GRID = [0.6, 0.7, 0.8, 0.9, 1.0]
BOOT_B, BOOT_SEED = 2000, 20261201


def load_records(races_path: str, index_path: Path) -> list[dict]:
    data = json.loads(Path(races_path).read_text(encoding="utf-8"))
    idx = {r["race_id"]: r for r in json.loads(index_path.read_text(encoding="utf-8"))["races"]}
    out = []
    for rid, meta in idx.items():
        race = data.get(rid)
        if not race:
            continue
        horses = [h for h in race["horses"] if h.get("odds") and h["odds"] > 0 and isinstance(h.get("finish_position"), int)]
        fin = {h["finish_position"]: h["umaban"] for h in horses}
        if len(horses) < 5 or not all(k in fin for k in (1, 2, 3)):
            continue
        out.append({"race_id": rid, "race_date": race["race_date"], "name": meta["race_name"], "grade": meta["grade"],
                    "odds": {h["umaban"]: h["odds"] for h in horses}, "finish": {h["umaban"]: h["finish_position"] for h in horses},
                    "top3": (fin[1], fin[2], fin[3])})
    out.sort(key=lambda r: (r["race_date"], r["race_id"]))
    return out


def fit_alpha_lambda(train: list[dict]) -> tuple[float, float, float]:
    """学習期間の上位3頭の順序の対数尤度を最大化する (α, λ)。戻り値に市場(α=1,λ=1)比の改善量を含む。"""
    best, base = None, 0.0
    for r in train:
        q = pr.win_probs(r["odds"])
        base += pr.log_likelihood_top3(q, 1.0, r["top3"])
    for a in ALPHA_GRID:
        for lam in LAMBDA_GRID:
            ll = 0.0
            for r in train:
                p = pr.calibrate(pr.win_probs(r["odds"]), a)
                ll += pr.log_likelihood_top3(p, lam, r["top3"])
            if best is None or ll > best[0]:
                best = (ll, a, lam)
    return best[1], best[2], (best[0] - base) / max(len(train), 1)


def race_context(r: dict, alpha: float, lam: float) -> tuple[dict, dict]:
    q = pr.win_probs(r["odds"])
    p = pr.calibrate(q, alpha)
    mp = pr.ticket_probs(q)  # 市場（α=1, λ=1）
    ctx = {"p": p, "tp": pr.ticket_probs(p, lam), "mp": mp, "est": pr.estimated_odds(mp), "q": q, "bankroll": BANKROLL0}
    return ctx, st.marks_from_probs(p)


def metrics(rows: list[dict], rng_seed: int = BOOT_SEED) -> dict:
    n = len(rows)
    stake = sum(x["stake"] for x in rows)
    pay = sum(x["payout"] for x in rows)
    net = [x["payout"] - x["stake"] for x in rows]
    cum, peak, mdd, equity = 0, 0, 0, []
    for v in net:
        cum += v
        peak = max(peak, cum)
        mdd = max(mdd, peak - cum)
        equity.append(cum)
    streak = best = 0
    for v in net:
        streak = streak + 1 if v < 0 else 0
        best = max(best, streak)
    hit = [x["payout"] > 0 for x in rows]
    rng = random.Random(rng_seed)
    boots = []
    for _ in range(BOOT_B):
        s = [rows[rng.randrange(n)] for _ in range(n)]
        sp = sum(x["stake"] for x in s)
        boots.append(sum(x["payout"] for x in s) / sp * 100 if sp else 0.0)
    boots.sort()
    on_ban = sum(x["stake_on_honmei"] for x in rows)
    flop = [x for x in rows if not x["honmei_top3"]]
    return {
        "races": n, "stake": stake, "payout": pay, "net": pay - stake,
        "roi": pay / stake * 100 if stake else 0.0,
        "roi_ci95": [boots[int(0.025 * BOOT_B)], boots[int(0.975 * BOOT_B) - 1]],
        "hit_rate": sum(hit) / n * 100,
        "principal_recovery_rate": sum(1 for x in rows if x["payout"] >= x["stake"]) / n * 100,  # 元本回収レース率
        "torigami_rate": sum(1 for x in rows if 0 < x["payout"] < x["stake"]) / n * 100,
        "total_loss_rate": sum(1 for h in hit if not h) / n * 100,
        "max_losing_streak": best, "max_drawdown": mdd,
        "honmei_dependency": on_ban / stake * 100 if stake else 0.0,  # ◎を含む買い目への投資割合
        "roi_when_honmei_flops": (sum(x["payout"] for x in flop) / sum(x["stake"] for x in flop) * 100) if flop and sum(x["stake"] for x in flop) else None,
        "honmei_flop_races": len(flop),
        "skip_rate": 0.0, "avg_stake": stake / n if n else 0.0,
        "final_bankroll": BANKROLL0 + (pay - stake), "equity": equity,
    }


def run(records: list[dict], payouts: dict) -> dict:
    windows = walk_forward_windows(records, 24, 3, 3)
    per_strategy: dict[str, list[dict]] = {n: [] for n in st.REGISTRY}
    by_type: dict[str, dict[str, list]] = {n: {} for n in st.REGISTRY}
    details: dict[str, list[dict]] = {n: [] for n in st.REGISTRY}
    fits, skipped = [], []
    mark_stats = {m: {"n": 0, "win": 0, "top2": 0, "top3": 0} for m in st.MARK_ORDER}
    cal = {"n": 0, "ll_model": 0.0, "ll_market": 0.0, "top3_ll_model": 0.0, "top3_ll_market": 0.0, "bins": [[0, 0.0, 0] for _ in range(10)]}
    ev_fallback = {n: 0 for n in st.REGISTRY}
    skipped_by: dict[str, int] = {}
    cum = {n: 0 for n in st.REGISTRY}  # 戦略ごとの累積損益（運用資金の増減。レース予算の上限は増やさない＝追い上げ禁止）
    for w in windows:
        train_end, test_end = parse_date(w["train_end"]) if isinstance(w["train_end"], str) else w["train_end"], \
            parse_date(w["test_end"]) if isinstance(w["test_end"], str) else w["test_end"]
        train = [r for r in records if parse_date(r["race_date"]) < train_end]
        test = [r for r in records if train_end <= parse_date(r["race_date"]) < test_end]
        alpha, lam, gain = fit_alpha_lambda(train)
        fits.append({"train_end": train_end.isoformat(), "test_end": test_end.isoformat(), "train_races": len(train),
                     "test_races": len(test), "alpha": alpha, "lambda": lam, "train_top3_ll_gain_per_race": gain})
        for r in test:
            pay = payouts.get(r["race_id"])
            if not pay or "error" in pay or not all(k in pay for k in ("tansho", "umaren", "wide", "fuku3")):
                skipped.append({"race_id": r["race_id"], "reason": "払戻なし" if not pay else "払戻の券種欠落/エラー"})
                continue
            ctx, m = race_context(r, alpha, lam)
            honmei = m["by_mark"]["◎"]
            winner = r["top3"][0]
            # 予想印の精度・確率校正（予想精度。馬券効率とは別に評価する）
            for mk, u in m["by_mark"].items():
                ms = mark_stats[mk]
                ms["n"] += 1
                ms["win"] += r["finish"][u] == 1
                ms["top2"] += r["finish"][u] <= 2
                ms["top3"] += r["finish"][u] <= 3
            cal["n"] += 1
            cal["ll_model"] += -math.log(ctx["p"][winner])
            cal["ll_market"] += -math.log(ctx["q"][winner])
            cal["top3_ll_model"] += pr.log_likelihood_top3(ctx["p"], lam, r["top3"])
            cal["top3_ll_market"] += pr.log_likelihood_top3(ctx["q"], 1.0, r["top3"])
            for u, pv in ctx["p"].items():
                b = min(int(pv * 10), 9)
                cal["bins"][b][0] += 1
                cal["bins"][b][1] += pv
                cal["bins"][b][2] += u == winner
            for name in st.REGISTRY:
                ctx_s = dict(ctx, _flags={}, bankroll=max(BANKROLL0 + cum[name], 1000))
                tickets = st.build(name, ctx_s, m)
                if not tickets:  # 見送り（許容戦略のみ）: 損益0、レース数には数えない
                    skipped_by[name] = skipped_by.get(name, 0) + 1
                    continue
                total, detail = settle(tickets, pay)
                stake = sum(t.amount for t in tickets)
                cum[name] += total - stake
                per_strategy[name].append({
                    "race_id": r["race_id"], "stake": stake, "payout": total,
                    "stake_on_honmei": sum(t.amount for t in tickets if honmei in t.numbers),
                    "honmei_top3": r["finish"][honmei] <= 3})
                for t, d in zip(tickets, detail):
                    bt = by_type[name].setdefault(t.type, [0, 0])
                    bt[0] += t.amount
                    bt[1] += d["payout"]
                    pm, mk = ctx["tp"][t.type][t.numbers], ctx["mp"][t.type][t.numbers]
                    d["p"] = round(pm, 5)                                  # 推定的中確率（モデル）
                    d["est_odds"] = round(ctx["est"][t.type][t.numbers], 2)  # 推定オッズ（発走前の単勝由来）
                    d["ev"] = round(pm / mk * (1 - pr.TAKEOUT[t.type]), 3)  # 期待回収率（倍）
                    d["actual_odds"] = round(d["payout"] / t.amount, 2) if d["payout"] else 0.0  # 実際の確定払戻倍率（精算のみ）
                if ctx_s["_flags"].get("ev_fallback"):
                    ev_fallback[name] += 1
                details[name].append({"race_id": r["race_id"], "race_date": r["race_date"], "name": r["name"], "stake": stake, "payout": total,
                                      "marks": m["by_mark"], "top3": list(r["top3"]), "tickets": detail})
    # 集計
    out_strategies = []
    for name, rows in per_strategy.items():
        if not rows:
            continue
        mt = metrics(rows)
        mt["by_ticket_type"] = {k: {"stake": v[0], "payout": v[1], "roi": v[1] / v[0] * 100 if v[0] else None} for k, v in by_type[name].items()}
        mt["ev_fallback_races"] = ev_fallback[name]
        mt["skipped_races"] = skipped_by.get(name, 0)
        out_strategies.append({"name": name, "label": st.REGISTRY[name][1], "metrics": mt, "recent_races": details[name][-10:]})
    calibration = {
        "races": cal["n"],
        "win_logloss_model": cal["ll_model"] / max(cal["n"], 1), "win_logloss_market": cal["ll_market"] / max(cal["n"], 1),
        "top3_loglik_model": cal["top3_ll_model"] / max(cal["n"], 1), "top3_loglik_market": cal["top3_ll_market"] / max(cal["n"], 1),
        "reliability": [{"bin": f"{i / 10:.1f}-{(i + 1) / 10:.1f}", "n": b[0], "mean_pred": b[1] / b[0] if b[0] else None,
                         "freq": b[2] / b[0] if b[0] else None} for i, b in enumerate(cal["bins"])],
    }
    n_cal = sum(b[0] for b in cal["bins"])
    calibration["ece"] = sum(abs(b[1] / b[0] - b[2] / b[0]) * b[0] for b in cal["bins"] if b[0]) / max(n_cal, 1)
    marks = {mk: {"races": s["n"], "win_rate": s["win"] / s["n"] * 100 if s["n"] else None,
                  "top2_rate": s["top2"] / s["n"] * 100 if s["n"] else None,
                  "top3_rate": s["top3"] / s["n"] * 100 if s["n"] else None} for mk, s in mark_stats.items()}
    return {"fits": fits, "strategies": out_strategies, "calibration": calibration, "marks": marks, "skipped": skipped,
            "evaluated_races": cal["n"], "windows": len(windows)}


def render_report(res: dict) -> str:
    """結果の要約（Markdown）。数値は実行結果のみ。改善効果は断定しない。"""
    m = res["meta"]
    lines = ["# 馬券戦略バックテスト（仮想運用・暫定）", "",
             f"- 生成: {m['generated_at']} / {m['status']}", f"- 対象: {m['universe']}",
             f"- 評価: ウォークフォワード {res['windows']}窓 / 評価 {res['evaluated_races']}レース / 払戻 {m['payout_coverage']} / 除外 {len(res['skipped'])}",
             f"- 制約: 上限{m['constraints']['race_budget']}円/レース・100円単位・見送り不可・追い上げ禁止・初期資金{m['constraints']['bankroll0']}円", "",
             "## 戦略比較（回収率の降順。95%区間はレース単位のブートストラップ）", "",
             "| 戦略 | 回収率 | 95%区間 | 純損益 | 的中率 | 元本回収 | トリガミ | 全損 | 最大連敗 | 最大DD | ◎依存 | ◎凡走時ROI |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in sorted(res["strategies"], key=lambda x: -x["metrics"]["roi"]):
        x = s["metrics"]
        flop = f"{x['roi_when_honmei_flops']:.1f}%" if x["roi_when_honmei_flops"] is not None else "---"
        lines.append(f"| {s['name']} | {x['roi']:.1f}% | {x['roi_ci95'][0]:.0f}〜{x['roi_ci95'][1]:.0f}% | {x['net']:+,}円 | {x['hit_rate']:.1f}% | "
                     f"{x['principal_recovery_rate']:.1f}% | {x['torigami_rate']:.1f}% | {x['total_loss_rate']:.1f}% | {x['max_losing_streak']} | "
                     f"{x['max_drawdown']:,}円 | {x['honmei_dependency']:.1f}% | {flop} |")
    c = res["calibration"]
    lines += ["", "## 予想精度（印）と確率校正", "", "| 印 | 勝率 | 連対率 | 3着内率 |", "|---|---|---|---|"]
    for k, v in res["marks"].items():
        lines.append(f"| {k} | {v['win_rate']:.1f}% | {v['top2_rate']:.1f}% | {v['top3_rate']:.1f}% |")
    lines += ["", f"- 勝者の対数損失: モデル {c['win_logloss_model']:.4f} / 市場 {c['win_logloss_market']:.4f}（低いほど良い）",
              f"- 上位3頭の順序の対数尤度: モデル {c['top3_loglik_model']:.3f} / 市場 {c['top3_loglik_market']:.3f}（高いほど良い）、ECE {c['ece']:.4f}", "",
              "## 窓ごとの当てはめ（学習期間のみ）", "", "| 評価終了 | 学習 | 評価 | α | λ | 学習の改善/レース |", "|---|---|---|---|---|---|"]
    for f in res["fits"]:
        lines.append(f"| {f['test_end']} | {f['train_races']} | {f['test_races']} | {f['alpha']} | {f['lambda']} | {f['train_top3_ll_gain_per_race']:.4f} |")
    lines += ["", "## 前提と限界", ""] + [f"- {a}" for a in m["assumptions"]]
    if res["skipped"]:
        lines += ["", "## 除外したレース（推測で補っていない）", ""] + [f"- {x['race_id']}: {x['reason']}" for x in res["skipped"]]
    return "\n".join(lines) + "\n"


def selftest() -> None:
    # 指標の算術（既知の入力）
    rows = [{"race_id": "a", "stake": 10000, "payout": 0, "stake_on_honmei": 10000, "honmei_top3": False},
            {"race_id": "b", "stake": 10000, "payout": 5000, "stake_on_honmei": 5000, "honmei_top3": True},
            {"race_id": "c", "stake": 10000, "payout": 25000, "stake_on_honmei": 0, "honmei_top3": True},
            {"race_id": "d", "stake": 10000, "payout": 0, "stake_on_honmei": 10000, "honmei_top3": False}]
    m = metrics(rows)
    assert m["roi"] == 30000 / 40000 * 100 and m["net"] == -10000
    assert m["hit_rate"] == 50.0 and m["total_loss_rate"] == 50.0
    assert m["torigami_rate"] == 25.0 and m["principal_recovery_rate"] == 25.0
    assert m["max_losing_streak"] == 2 and m["max_drawdown"] == 15000, (m["max_losing_streak"], m["max_drawdown"])
    assert m["honmei_dependency"] == 25000 / 40000 * 100
    assert m["roi_when_honmei_flops"] == 0.0 and m["honmei_flop_races"] == 2
    assert m["skip_rate"] == 0.0 and m["roi_ci95"][0] <= m["roi"] <= m["roi_ci95"][1] + 1e-9
    # 較正の当てはめ: 市場が人気薄を過小評価する合成データで α<1 が選ばれる
    rng = random.Random(1)
    train = []
    for i in range(120):
        odds = {u: o for u, o in zip(range(1, 9), (2.0, 3.0, 5.0, 8.0, 12.0, 20.0, 30.0, 50.0))}
        q = pr.win_probs(odds)
        flat = pr.calibrate(q, 0.7)
        order, left = [], dict(flat)
        for _ in range(3):
            tot = sum(left.values())
            x, acc, pick = rng.random() * tot, 0.0, None
            for u, v in sorted(left.items()):
                acc += v
                if x <= acc:
                    pick = u
                    break
            order.append(pick)
            left.pop(pick)
        train.append({"odds": odds, "top3": tuple(order)})
    a, lam, gain = fit_alpha_lambda(train)
    assert a < 1.0 and gain > 0, (a, lam, gain)
    print("backtest.py 自己テストOK（指標の算術、較正の当てはめ）")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--races")
    ap.add_argument("--payouts", default=str(HERE.parent / ".cache" / "payouts_full.json"))
    ap.add_argument("--out", default=str(HERE / "results"))
    a = ap.parse_args()
    if a.selftest:
        selftest()
        sys.exit(0)
    records = load_records(a.races, HERE.parent.parent / "data" / "reference" / "race_index.json")
    payouts = json.loads(Path(a.payouts).read_text(encoding="utf-8"))
    result = run(records, payouts)
    result["meta"] = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": "仮想運用・暫定（実際の馬券購入ではない。改善効果は断定しない）",
        "universe": f"JRA G1〜G3 平地 {len(records)}レース（Release alpha-factory-data-v1、2023-01〜2025-12）",
        "payout_coverage": f"評価窓 {result['evaluated_races']}/{result['evaluated_races'] + len(result['skipped'])}レースで払戻あり（学習期間のレースは払戻を使わないため取得していない）",
        "constraints": {"race_budget": BUDGET, "unit": 100, "skip": "不可（全レース購入）", "bankroll0": BANKROLL0, "chase": "禁止"},
        "assumptions": ["印は確率モデル上位5頭の市場印（代理）。実際のAI印は9レース分のみで、この規模の検証に使えない",
                        "勝率の元は確定単勝オッズ（発走前の取得時刻は未検証）。確定払戻は精算専用",
                        "組合せの発走前オッズは無いため、期待値は単勝由来の推定。精算は実払戻",
                        "評価はウォークフォワード5窓（学習24か月・評価3か月）の評価期間のみ。標本が小さく、信頼区間は広い",
                        "較正したモデルの確率は市場と大きく違わず、期待値が1を超える買い目が少ない。ケリー系は期待値が全て負のため最低額(1,000円)購入にフォールバックし、3種が同一になる。期待値選別も閾値未達が多く EV上位3点にフォールバックする（件数は戦略ごとの ev_fallback_races）"],
    }
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / "strategy_backtest.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    (Path(a.out) / "strategy_backtest.md").write_text(render_report(result), encoding="utf-8")
    print(f"評価 {result['evaluated_races']}レース / 除外 {len(result['skipped'])}レース / 戦略 {len(result['strategies'])}")
