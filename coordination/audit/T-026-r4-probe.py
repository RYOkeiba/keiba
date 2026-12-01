from datetime import date, timedelta
import backtest_batch as b
rows = []
for i in range(120):
    day = str(date(2024, 1, 1) + timedelta(days=i))
    rows.append(dict(race_date=day, race_id=day, decision_time=day+'T09:00:00Z',
                     post_time=day+'T10:00:00Z', horses=[dict(umaban=1, finish_position=1, market_prob=1.)]))
cache = b.build_feature_cache(rows, lambda r: [(r['horses'][0], {'fetched_at':r['race_date']+'T08:00:00Z'})])
spec = b.frozen_split_spec(rows,1,1,1)
class Observed(Exception): pass
def probe(train, test, fc):
    first, last = test[0]['race_id'], test[-1]['race_id']
    assert fc[last,1]['fetched_at'] > first+'T09:00:00Z'
    raise Observed((first,last,fc[last,1]['fetched_at']))
try:
    b.evaluate_batch(spec,rows,{'probe':probe},cache,expected_sha256=spec['sha256'],correction_method='none',lockbox_start='2025-01-01',ledger_path=None)
except Observed as e:
    print(e)
