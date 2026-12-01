import backtest_batch as b
from datetime import date,timedelta
r={'race_id':'r','race_date':'2025-01-01','decision_time':'2025-01-01T09:00:00+09:00','horses':[{'umaban':1,'finish_position':1,'market_prob':.8}]}
def cache(record,ts):
 return b.build_feature_cache([record],lambda view:[(h,{'v':tuple(sorted(h)), 'fetched_at':ts}) for h in view['horses']])
assert cache(r,'2024-12-31T23:59Z')==cache(dict(r,horses=[{'umaban':1,'finish_position':2,'market_prob':.2}]),'2024-12-31T23:59Z')
for k,record,ts in [('late',r,'2025-01-01T01:00Z'),('equal',r,'2025-01-01T00:00Z'),('missing',dict(r,decision_time=None),'2030-01-01T00:00Z')]:
 try: cache(record,ts);print(k,'accepted')
 except b.LeakError: print(k,'rejected')
rows=[dict(r,race_id=str(i),race_date=(date(2020,1,1)+timedelta(days=i)).isoformat()) for i in range(120)]
spec=b.frozen_split_spec(rows,1,1,1)
def probe(train,test,fc):
 assert ('lockbox',1) in fc
 raise RuntimeError('future cache visible')
try:b.evaluate_batch(spec,rows,{'probe':probe},{('lockbox',1):{'fetched_at':'2030-01-01T00:00Z'}},expected_sha256=spec['sha256'],correction_method='holm',lockbox_start='2021-01-01',ledger_path=None)
except RuntimeError as e:print(e)
