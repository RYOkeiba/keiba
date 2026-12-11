# PR #226 合成ペア検証

2026-12-11 claim=cx PR226@a5f61a858e5fdd7747ba92ad3f4413b89dc5c6a8 合成検証。期待値=除去損失−全損失 ln(1.5),ln(0.5) 許容1e-12、発走同時ロック・予測変更・再ハッシュ後の出走集合不一致は採点0、推薦なし。

2026-12-11 PR226 合成範囲PASS 既存7件成功。独立5件中2件採点（+0.4054651081081644、−0.6931471805599453）、発走同時・予測改変・再ハッシュ済み出走集合不一致は順に unverified_timing / unverified_pair_evidence / invalid_pair。推薦なし、昇格false。上流証跡・実データ・Lockbox未検証。T-026 HOLD継続。reviewer=Muse,Claude Code

対象SHAの ml_pipeline/evolution で python -m unittest test_shadow_ablation を実行後、以下を Python 3.10 以上で実行する。既存fixture生成を利用し、期待値は独立計算した。

```python
import math
from test_shadow_ablation import row, fixture, IDS, a

rows = [row(), row("r2", winner="2"), row("r3"), row("r4"), row("r5")]
rows[2]["locked_at"] = rows[2]["post_time"]
rows[3]["full_scores"] = {"1": .6, "2": .4}
rows[4]["without_feature_scores"] = {"1": .5, "3": .5}
rows[4]["forecast_sha256"] = a.immutable_digest(rows[4], *IDS)
out = a.assess(fixture(*rows))
assert out["recommendation"] is None and out["production_promotion"] is False
assert (out["n_scored"], out["n_unscored"]) == (2, 3)
for item, expected in zip(out["race_audit"], [math.log(1.5), math.log(.5), None, None, None], strict=True):
    value = item["incremental_value"]
    print(item["race_id"], value, item["reason"])
    assert value is None if expected is None else abs(value - expected) <= 1e-12
```
