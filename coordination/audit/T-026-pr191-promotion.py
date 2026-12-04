from datetime import date, timedelta
from math import exp
import backtest_batch as bt

def predict(train, views, features):
    race = views[0]
    i = int(race["race_id"])
    diff = (-0.15 + 0.20 * ((i % 12) - 5.5) / 5.5)
    p = 0.5 * exp(-diff)
    return {(str(i), 1): p, (str(i), 2): 1-p}

for size in (99, 100):
    rows = []
    for i in range(size+1):
        day = (date(2022,1,1) + timedelta(days=0 if i==0 else 31+(i-1)*30)).isoformat()
        rows.append(dict(race_id=str(i),race_date=day,decision_time=day+"T08:00:00Z",
                         post_time=day+"T09:00:00Z",result_time=day+"T10:00:00Z",
                         horses=[dict(umaban=k,finish_position=k,market_prob=.5) for k in (1,2)]))
    boundary="2035-01-01"
    spec=bt.frozen_split_spec(rows,1,101,101,allowed_features={"snap":["p"]},
        lockbox_start=boundary,hypothesis_family={"H":bt.hypothesis_definition_sha(predict)},
        correction_method="holm",assumptions=dict(dependence_unit="calendar month",
        symmetry="synthetic symmetric loss offsets",declared_by="cx"))
    window,=bt.evaluate_batch(spec,rows,{"H":predict},{},expected_sha256=spec["sha256"],
        correction_method="holm",lockbox_start=boundary,mode="selftest",ledger_path=None)["results"]["H"]
    stats=window["stats"]
    print(size,window["n_races"],stats["ci95"],stats["p_holm"],stats["promotion_pass"],stats["promotion_refusal"])
    assert window["n_races"]==size and stats["ci95"][1]<0 and stats["p_holm"]<.01
    assert stats["promotion_pass"] == (size==100)
