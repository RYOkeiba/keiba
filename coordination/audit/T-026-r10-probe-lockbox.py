from datetime import date,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import backtest_batch as b
rows=[]
for i in range(95):
    day=str(date(2024,1,1)+timedelta(days=i))
    rows.append(dict(race_id=day,race_date=day,decision_time=day+'T09:00+09:00',post_time=day+'T10:00+09:00',horses=[dict(umaban=j,finish_position=j,market_prob=.5) for j in (1,2)]))
def spec(proxy):
    return b.frozen_split_spec(rows,1,1,1,allowed_features={'snapshot':['p']},allow_post_time_as_result_proxy=proxy)
def predict(train,test,cache):
    return {(test[0]['race_id'],j):.5 for j in (1,2)}
with TemporaryDirectory() as tmp:
    s=spec('false')
    print('string_false_enables_proxy',s['allow_post_time_as_result_proxy'])
    for bound in ['2024-02-01','2025-01-01']:
        ledger=Path(tmp)/bound
        try:
            b.evaluate_batch(s,rows,{'h':predict},{},expected_sha256=s['sha256'],correction_method='holm',lockbox_start=bound,ledger_path=ledger)
        except b.LeakError:
            pass
        print(bound,[(v['event'],v['status']) for v in b.load_runs(ledger)])
