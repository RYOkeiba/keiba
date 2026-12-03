"""T-026 第5ラウンド FAIL2 の決着材料（監査側の再構成 DGP）。

監査の再構成（保存済み仕様ではない・要約に最も素直に合う逆算）:
  - 潜在ショック S_i ∈ {-1,+1} を iid 1/2 で 12 個（i = 0..11）。総数 2^12 = 4096 の符号ベクトルは等確率。
  - S_i は連続 8 四半期に反復（潜在ブロック i は四半期 8i .. 8i+7）。計 96 四半期クラスタ。
  - 各四半期 5 レース。各レースの差 d = S_i · v。計 480 レース。潜在独立単位 = 12（各 40 レース、等サイズ）。

判定: 実装のゲートをそのまま通す（primary_comparison → promotion_gate）。
  - primary_comparison は暦四半期（96 クラスタ）で Hoeffding。全クラスター同符号ガードあり。
  - Holm: 仮説×窓の family 数 m を仮定し、p_holm = min(1, m·p_raw)（単一仮説の Holm＝Bonferroni）。
    m は未確定のため、1・3・10 の 3 通りを出す（監査側は ×10 を用いた）。
  - promotion_gate(ids, mean, ci95_upper, p_holm): 一意レース数 ≥ 100、平均 < 0、CI 上限 < 0、p_holm ≤ ALPHA（0.05/3）。

列挙: 全 4096 符号ベクトルを評価し、昇格する集合と、その確率 Σ 1/4096 を求める（v ごと、m ごと）。
出力は JSON（coordination/audit/fail2_settlement.json）。

実行: python3 coordination/audit/fail2_settlement.py  （ml_pipeline を import する。リポジトリ直下で実行）
"""
from __future__ import annotations

import itertools
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml_pipeline"))
sys.path.insert(0, str(ROOT / "ml_pipeline" / "alpha_factory"))

import t001_contract as t  # noqa: E402
from guillotine import ALPHA, promotion_gate  # noqa: E402

N_LATENT = 12
QUARTERS_PER_LATENT = 8
RACES_PER_QUARTER = 5
FAMILY_SIZES = (1, 3, 10)  # Holm の family 数（仮定。監査側は 10 を用いた）
VS = (6.0, 6.2147)  # 6.2147 は監査側の raw p 0.0000605 の逆算に近い値（v の記録は無い）


def build_races(signs: tuple[int, ...], v: float) -> list:
    races = []
    for g in range(N_LATENT * QUARTERS_PER_LATENT):
        latent = g // QUARTERS_PER_LATENT
        day_base = datetime(2026 + g // 4, 1 + 3 * (g % 4), 15, 12, 0)
        for j in range(RACES_PER_QUARTER):
            d = signs[latent] * v
            day = day_base.replace(minute=j)
            races.append(t._race_with_diff(g * RACES_PER_QUARTER + j, d, day))
    return races


def gate_decision(res: dict, ids: list[str], m: int) -> bool:
    p_holm = min(1.0, m * res["p_one_sided"])
    return promotion_gate(ids, res["mean_diff_model_minus_market"], res["ci95"][1], p_holm)


def main() -> None:
    out: dict = {"dgp": "latent_signs_12_x8_quarters_x5_races", "alpha": ALPHA,
                 "family_sizes": list(FAMILY_SIZES), "results": {}}
    for v in VS:
        counts = {m: 0 for m in FAMILY_SIZES}
        raw_counts = 0  # 参考: 同符号ガード＋平均＋CI のみ（Holm 無し、p 無視）
        by_X: dict = {}
        for signs in itertools.product((-1, 1), repeat=N_LATENT):
            X = sum(1 for s in signs if s < 0)
            races = build_races(signs, v)
            ids = [r.race_id for r in races]
            res = t.primary_comparison(races)
            if res["satisfied"]:
                raw_counts += 1
            for m in FAMILY_SIZES:
                if gate_decision(res, ids, m):
                    counts[m] += 1
                    by_X.setdefault(m, {}).setdefault(X, 0)
                    by_X[m][X] += 1
        total = 2 ** N_LATENT
        out["results"][str(v)] = {
            "n_clusters": N_LATENT * QUARTERS_PER_LATENT,
            "n_races": N_LATENT * QUARTERS_PER_LATENT * RACES_PER_QUARTER,
            "promoted_vectors_by_m": {str(m): counts[m] for m in FAMILY_SIZES},
            "false_promotion_prob_by_m": {str(m): counts[m] / total for m in FAMILY_SIZES},
            "promoted_by_X_by_m": {str(m): {str(x): c for x, c in sorted(d.items())} for m, d in by_X.items()},
            "reference_satisfied_no_p_no_holm": raw_counts / total,
        }
        print(f"v={v}: " + "; ".join(
            f"m={m}: {counts[m]}/{total}={counts[m] / total * 100:.4f}%" for m in FAMILY_SIZES)
            + f"; ref(satisfied, no p): {raw_counts / total * 100:.4f}%", flush=True)
    path = ROOT / "coordination" / "audit" / "fail2_settlement.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("written:", path)


if __name__ == "__main__":
    main()
