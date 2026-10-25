#!/usr/bin/env python3
"""月次振り返り: data/stats/bets_ledger.jsonl（実レースのみ）を集計し、
compute_backtest_stats.pyの関数で回収率・ドローダウン・信頼区間を算出して
data/stats/monthly/{YYYY-MM}.md に書き出す。--cumulativeで全期間の累計も出せる
（判定日2027-04-30の最終判定は、単月ではなく累計で行うため。2026-10-25、外部監査
3回目で「月次しか無く累計判定の仕組みが無い」と指摘され追加）。

設計方針(methodology/verification_design.md): 数値はPythonコードの出力が唯一の正。
サンプル数が少ない月は「判断不可」と明記する（過大な結論を出さない）。

使い方:
    python3 scripts/monthly_review.py            # 今月分を集計
    python3 scripts/monthly_review.py 2026-10    # 指定月を集計
    python3 scripts/monthly_review.py --cumulative # 全期間の累計（最終判定用）
    python3 scripts/monthly_review.py --selftest # 自己テストのみ（ファイル出力なし）
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compute_backtest_stats import (  # noqa: E402
    determine_tier,
    max_drawdown,
    paired_diff_confidence_interval,
    roi,
    roi_excluding_max_payout,
    wilson_score_interval,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LEDGER_PATH = PROJECT_ROOT / "data" / "stats" / "bets_ledger.jsonl"
FAVORITE_LEDGER_PATH = PROJECT_ROOT / "data" / "stats" / "favorite_ledger.jsonl"
MONTHLY_DIR = PROJECT_ROOT / "data" / "stats" / "monthly"
# methodology/v1_2026-10.md（固定・変更不可）:
# 「合格条件: AI回収率 > 毎レース1番人気単勝の回収率、かつ結果の出たレースが20以上」
MIN_RACES_TO_REVISE = 10  # methodology/README.mdの改訂ルール（手法を改訂してよい最低条件）
MIN_RACES_FINAL_JUDGEMENT = 20  # v1_2026-10.mdの最終合否判定基準（固定・変更不可）


def load_ledger(path: Path) -> list[dict]:
    if not path.exists():
        return []
    bets = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        bets.append(json.loads(line))
    return bets


def bets_for_month(bets: list[dict], yyyy_mm: str) -> list[dict]:
    return sorted(
        (b for b in bets if b.get("date", "").startswith(yyyy_mm)),
        key=lambda b: b.get("date", ""),
    )


def ledger_consistency_warnings(ai_bets: list[dict], favorite_bets: list[dict]) -> list[str]:
    """bets_ledger.jsonlとfavorite_ledger.jsonlの対応関係をチェックする
    （2026-10-25、外部監査3回目で指摘: 比較処理はあるが台帳同士の整合性検査が無かった）。
    ベースライン比較が成立する前提（同一レース集合・favorite側は1レース1行）を確認する。"""
    warnings = []
    ai_races = {b["race_id"] for b in ai_bets}
    fav_races = {b["race_id"] for b in favorite_bets}

    only_ai = sorted(ai_races - fav_races)
    if only_ai:
        warnings.append(f"AI台帳にのみ存在するレース（favorite_ledger記録漏れ）: {only_ai}")
    only_fav = sorted(fav_races - ai_races)
    if only_fav:
        warnings.append(f"favorite台帳にのみ存在するレース（bets_ledger記録漏れ、"
                         f"見送りならstake:0で記録されているはず）: {only_fav}")

    fav_counts: dict[str, int] = {}
    for b in favorite_bets:
        fav_counts[b["race_id"]] = fav_counts.get(b["race_id"], 0) + 1
    dup = sorted(rid for rid, c in fav_counts.items() if c > 1)
    if dup:
        warnings.append(f"favorite_ledgerに同じrace_idが複数行ある（1レース1行のはず）: {dup}")

    fav_stakes = {b["stake"] for b in favorite_bets}
    if len(fav_stakes) > 1:
        warnings.append(f"favorite_ledgerのstakeが統一されていない（{sorted(fav_stakes)}）。"
                         f"仮想投資額の変更があったなら根拠をcycle_audit.mdに記録すること")

    return warnings


def build_report(label: str, bets: list[dict], favorite_bets: list[dict] | None = None,
                  cumulative: bool = False) -> str:
    favorite_bets = favorite_bets or []
    races = sorted({b["race_id"] for b in bets})
    title = f"# {label} 累計振り返り（判定日2027-04-30の判断に使う）" if cumulative \
        else f"# {label} 月次振り返り（累積ではなく単月、中間報告）"
    lines = [title, "", f"- 対象レース数: {len(races)}", f"- 買い目件数: {len(bets)}"]

    if not bets:
        lines.append("- 対象なし（記録がありません）")
        return "\n".join(lines) + "\n"

    total_roi = roi(bets)
    dd = max_drawdown(bets)

    # 信頼区間はレース単位で計算する（買い目単位ではない）。
    # 1レースに複数買い目（例: 菊花賞の単勝+馬連2点）があっても、同一レースの結果は
    # 独立した試行ではないため、買い目件数をnにすると標本数を実際より多く見せてしまう
    # （2026-10-25の外部監査で指摘、実バグとして確認・修正）。
    # レース単位の成否は「そのレースの払戻合計が投資合計を上回ったか」で判定する。
    race_success = {}
    for b in bets:
        race_success.setdefault(b["race_id"], {"stake": 0, "payout": 0})
        race_success[b["race_id"]]["stake"] += b["stake"]
        race_success[b["race_id"]]["payout"] += b["payout"]
    race_successes = sum(1 for v in race_success.values() if v["payout"] > v["stake"])
    lo, hi = wilson_score_interval(race_successes, len(races))

    lines.append(f"- AI回収率: {total_roi:.1%}")
    lines.append(f"- 的中件数/買い目件数: {sum(1 for b in bets if b['payout'] > 0)}/{len(bets)}"
                  "（参考値、買い目単位）")
    lines.append(f"- レース単位の成功率95%信頼区間: {lo:.1%} - {hi:.1%}"
                  f"（n=レース数{len(races)}、「払戻>投資」のレースを成功と判定）")
    lines.append(f"- 最大ドローダウン: {dd}円")
    if len(bets) >= 2:
        lines.append(f"- 最大払戻1件除外後の回収率: {roi_excluding_max_payout(bets):.1%}（頑健性チェック）")

    tier = "判断保留"
    if favorite_bets:
        fav_roi = roi(favorite_bets)
        lines.append(f"- 1番人気単勝の回収率（同一レース・同額のベースライン）: {fav_roi:.1%}")
        lines.append(f"- AI回収率 - 1番人気単勝回収率（点推定）: {total_roi - fav_roi:+.1%}")

        # レース単位でペアリングした回収率差のブートストラップ信頼区間
        # （点推定の差だけでは「信頼区間を考慮しても上回るか」を判定できないため追加。
        # 2026-10-25、外部監査3回目で指摘。4回目の監査で、円ベースの純損益差では
        # 固定合格条件＝回収率の比較と整合しない反例（AI全見送りvs1番人気全敗で
        # 誤って「支持」になる）が見つかり、回収率そのものの差に修正した）
        pd = paired_diff_confidence_interval(bets, favorite_bets)
        if pd["reliable"]:
            lines.append(f"- レース単位でペアリングした回収率差(AI-1番人気)95%信頼区間: "
                         f"{pd['ci_low']:+.1%} 〜 {pd['ci_high']:+.1%}（n={pd['n']}、ブートストラップ）")
        else:
            lines.append(f"- レース単位の回収率差の信頼区間: 計算不可（ペアになるレース数n={pd['n']}が不足）")
        if pd["n"] != len(races):
            lines.append(f"  ⚠️ AI台帳のレース数({len(races)})とペアになったレース数({pd['n']})が"
                         f"異なります。台帳の不一致がある可能性（下記の整合性チェック参照）")
        # 最終判定に使うレース数は、AI台帳の件数ではなく実際にペアリングできた件数(pd["n"])。
        # 台帳が食い違っている場合、AI側だけ20件あっても信頼区間の実サンプル数は
        # それより少ないことがあるため（2026-10-25、外部監査4回目で指摘、修正）。
        tier = determine_tier(pd["n"], pd["ci_low"], pd["ci_high"], MIN_RACES_FINAL_JUDGEMENT)

        warnings = ledger_consistency_warnings(bets, favorite_bets)
        if warnings:
            lines.append("")
            lines.append("⚠️ 台帳の整合性に問題があります（比較の前提が崩れている可能性）:")
            for w in warnings:
                lines.append(f"  - {w}")
            # 台帳が不一致のまま「支持」「不支持」と断定しない。比較に使うデータの妥当性も
            # 固定合格条件の一部として扱う（2026-10-25、外部監査5回目で指摘、修正）。
            if tier != "判断保留":
                lines.append(f"  → 台帳不一致のため、判定区分を「{tier}」から「判断保留」に強制変更")
            tier = "判断保留"
    else:
        lines.append("- ⚠️ ベースライン(1番人気単勝)の記録が無いため比較できません"
                      "（data/stats/favorite_ledger.jsonlへの記録漏れ）")

    lines.append("")
    lines.append(f"**最終判定区分（methodology/verification_design.mdの3区分）: {tier}**")
    # methodology/v1_2026-10.md（固定・変更不可）: 最終合否判定は結果20レース以上が条件。
    # 10レースは「手法を改訂してよい」ための別の最低条件（methodology/README.md）であり、
    # 最終判定の基準ではない（2026-10-25の外部監査で、この2つの基準の混同を指摘・修正）。
    if len(races) < MIN_RACES_TO_REVISE:
        lines.append(f"（対象レース数{len(races)}件は手法改訂の最低条件{MIN_RACES_TO_REVISE}件にも"
                      f"届いていない。参考値として見ること）")
    elif len(races) < MIN_RACES_FINAL_JUDGEMENT:
        lines.append(f"（対象レース数{len(races)}件。手法改訂の検討は可能だが、"
                      f"最終判定基準（v1_2026-10.md: {MIN_RACES_FINAL_JUDGEMENT}件以上）には未達）")
    elif not cumulative:
        lines.append("（この集計は単月。最終判定は--cumulativeでの累計集計を使うこと）")

    lines.append("")
    lines.append("## 対象レース一覧")
    for rid in races:
        names = {b["race_name"] for b in bets if b["race_id"] == rid}
        lines.append(f"- {rid}: {', '.join(sorted(names))}")

    return "\n".join(lines) + "\n"


def run_selftest() -> None:
    sample = [
        {"race_id": "r1", "race_name": "テストA", "date": "2099-01-05", "stake": 1000, "payout": 0},
        {"race_id": "r2", "race_name": "テストB", "date": "2099-01-10", "stake": 1000, "payout": 2500},
    ]
    favorite_sample = [
        {"race_id": "r1", "race_name": "テストA", "date": "2099-01-05", "stake": 1000, "payout": 1800},
        {"race_id": "r2", "race_name": "テストB", "date": "2099-01-10", "stake": 1000, "payout": 0},
    ]
    report = build_report("2099-01", sample, favorite_sample)
    assert "対象レース数: 2" in report
    assert "AI回収率: 125.0%" in report
    assert "1番人気単勝の回収率" in report
    assert "最終判定区分（methodology/verification_design.mdの3区分）: 判断保留" in report
    assert "手法改訂の最低条件10件にも届いていない" in report  # 2件 < MIN_RACES_TO_REVISE(10)

    # 20件以上のユニークなrace_idで最終判定基準に到達するケース
    big_sample = [dict(b, race_id=f"{b['race_id']}_{i}") for i, b in enumerate((sample * 11)[:20])]
    big_fav = [dict(b, race_id=f"{b['race_id']}_{i}") for i, b in enumerate((favorite_sample * 11)[:20])]
    big_report = build_report("2099-02", big_sample, big_fav, cumulative=True)
    assert "累計振り返り" in big_report
    assert "対象レース数: 20" in big_report
    assert "回収率差" in big_report

    # 15件のユニークなrace_idを作り、MIN_RACES_TO_REVISE(10) <= races < MIN_RACES_FINAL_JUDGEMENT(20) を狙う
    mid_sample = [dict(b, race_id=f"{b['race_id']}_{i}") for i, b in enumerate((sample * 8)[:15])]
    mid_report = build_report("2099-03", mid_sample)
    assert "最終判定基準（v1_2026-10.md: 20件以上）には未達" in mid_report  # 10件 <= races < 20件

    empty_report = build_report("2099-04", bets_for_month(sample, "2099-04"))
    assert "対象なし" in empty_report

    # ledger_consistency_warnings: 台帳不一致・重複・stake不統一を検出できるか
    mismatched_fav = [
        {"race_id": "r1", "race_name": "テストA", "date": "2099-01-05", "stake": 1000, "payout": 0},
        {"race_id": "r1", "race_name": "テストA", "date": "2099-01-05", "stake": 1000, "payout": 0},  # 重複
        {"race_id": "r3", "race_name": "テストC", "date": "2099-01-05", "stake": 2000, "payout": 0},  # stake不統一+AI台帳に無い
    ]
    warnings = ledger_consistency_warnings(sample, mismatched_fav)
    assert any("favorite_ledgerに同じrace_id" in w for w in warnings)
    assert any("favorite台帳にのみ存在する" in w for w in warnings)
    assert any("AI台帳にのみ存在する" in w for w in warnings)  # r2がfavorite側に無い
    assert any("stakeが統一されていない" in w for w in warnings)

    # 回帰テスト(2026-10-25、外部監査5回目で指摘): 台帳に整合性の問題（stake不統一等）が
    # あれば、信頼区間が明確に「支持」を示していても最終判定は「判断保留」に強制すること。
    # 比較に使うデータの妥当性そのものを判定条件の一部として扱う。
    ai_strong = [{"race_id": f"w{i}", "race_name": "テストW", "date": "2099-06-01",
                  "stake": 100, "payout": 300} for i in range(20)]
    fav_weak = [{"race_id": f"w{i}", "race_name": "テストW", "date": "2099-06-01",
                 "stake": 100, "payout": 0} for i in range(20)]
    fav_weak[0] = dict(fav_weak[0], stake=200)  # stake不統一を意図的に混入
    # 台帳が健全なら「支持」になるはずのデータであることを確認（前提の検証）
    sanity_tier = determine_tier(
        paired_diff_confidence_interval(ai_strong, fav_weak)["n"],
        paired_diff_confidence_interval(ai_strong, fav_weak)["ci_low"],
        paired_diff_confidence_interval(ai_strong, fav_weak)["ci_high"],
    )
    assert sanity_tier == "優位性を支持する証拠が得られた", (
        f"前提データがおかしい（本来は支持になるはず）: {sanity_tier}"
    )
    warn_report = build_report("2099-06", ai_strong, fav_weak, cumulative=True)
    # 「強制変更」の説明文に元のtier名（支持）が出るのは意図通り。最終判定行そのものが
    # 「判断保留」になっていることを確認する（説明文との混同を避けるため行単位で見る）
    final_line = next(l for l in warn_report.splitlines() if l.startswith("**最終判定区分"))
    assert final_line.endswith("判断保留**"), (
        f"台帳のstake不統一があるのに最終判定行が「支持」のままなのは誤り: {final_line}"
    )
    assert "判定区分を" in warn_report and "から「判断保留」に強制変更" in warn_report

    # 回帰テスト(2026-10-25、外部監査4回目で指摘): AI台帳のレース数とペアになった
    # レース数が食い違う場合、tierの判定にはペア数(pd["n"])を使うこと。
    # AI側に20件あっても、favorite側とペアになるのが数件ならその数で判定する。
    ai_20 = [dict(b, race_id=f"p{i}") for i, b in enumerate((sample * 10)[:20])]
    fav_only_2 = [dict(b, race_id=f"p{i}") for i, b in enumerate((favorite_sample * 1)[:2])]
    mismatch_report = build_report("2099-05", ai_20, fav_only_2, cumulative=True)
    assert "対象レース数: 20" in mismatch_report
    assert "ペアになったレース数(2)が" in mismatch_report
    # ペア数2 < MIN_RACES_FINAL_JUDGEMENT(20)なので「支持」にはならないはず
    assert "判断保留" in mismatch_report

    print("自己テストすべてOK")
    print(report)


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        run_selftest()
        return

    bets = load_ledger(LEDGER_PATH)
    favorite_bets = load_ledger(FAVORITE_LEDGER_PATH)

    if len(sys.argv) > 1 and sys.argv[1] == "--cumulative":
        report = build_report("累計", bets, favorite_bets, cumulative=True)
        out_path = MONTHLY_DIR / "cumulative.md"
    else:
        yyyy_mm = sys.argv[1] if len(sys.argv) > 1 else date.today().strftime("%Y-%m")
        month_bets = bets_for_month(bets, yyyy_mm)
        month_favorite_bets = bets_for_month(favorite_bets, yyyy_mm)
        report = build_report(yyyy_mm, month_bets, month_favorite_bets)
        out_path = MONTHLY_DIR / f"{yyyy_mm}.md"

    MONTHLY_DIR.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    print(report)
    print(f"書き出し: {out_path}")


if __name__ == "__main__":
    main()
