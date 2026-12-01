from datetime import date,timedelta
import backtest_batch as b
rows=[]
for i in range(120):
    d=str(date(2024,1,1)+timedelta(days=i))
    rows.append(dict(race_date=d,race_id=d,decision_time=d+'T09:00Z',post_time=d+'T10:00Z',horses=[dict(umaban=j,finish_position=j,market_prob=.5) for j in (1,2)]))
cache=b.build_feature_cache(rows,lambda r:[(h,{'fetched_at':r['race_date']+'T08:00Z'}) for h in r['horses']])
spec=b.frozen_split_spec(rows,1,1,1)
previous=None
def probe(train,test,fc):
    global previous
    r,=test
    rid=r['race_id']
    allowed={t['race_id'] for t in train}|{rid}
    assert all(key[0] in allowed for key in fc)
    pred={(rid,1):.5,(rid,2):.5}
    if previous:
        pred.update({(previous,1):.99,(previous,2):.01})
    previous=rid
    return pred
out=b.evaluate_batch(spec,rows,{'probe':probe},cache,expected_sha256=spec['sha256'],correction_method='none',lockbox_start='2025-01-01',ledger_path=None)
print([(w['n_races'],round(w['stats']['mean_diff_model_minus_market'],6)) for w in out['results']['probe']])
