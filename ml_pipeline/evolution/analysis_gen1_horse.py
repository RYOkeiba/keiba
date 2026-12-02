import sys,json,collections
sys.path.insert(0,'/home/user/keiba/ml_pipeline/evolution')
import population as P, model_v1 as M
pop=P.create_population(size=10, seed=0)
snap=json.load(open('/tmp/claude-0/evo/snapshot.json'))
for name in ['ind-01','ind-05']:
    ind=[i for i in pop if i.individual_id==name][0]
    bins=collections.defaultdict(lambda:[0,0]); mk=collections.Counter(); n=0
    for race in snap['races']:
        win=[h['horse_id'] for h in race['horses'] if h.get('finish_position')==1]
        if len(win)!=1: continue
        out=M.predict_race(race, ind.params, snapshot_id=snap['snapshot_id'], generated_at='x')
        n+=1
        for it in out['predictions']:
            b=min(int(it['win_probability']*20),19); bins[b][0]+=1; bins[b][1]+=(it['horse_id']==win[0])
        top=[it for it in out['predictions'] if it['mark']=='◎'][0]['horse_id']
        mk['n']+=1; mk['hon_win']+= top==win[0]
        mk['hon_top3']+= any(h['horse_id']==top and h['finish_position']<=3 for h in race['horses'])
    print(name,'races',n,'◎win%',round(100*mk['hon_win']/n,1),'◎top3%',round(100*mk['hon_top3']/n,1))
    for b in sorted(bins):
        c,w=bins[b]; print(f'  p {b/20:.2f}-{(b+1)/20:.2f}: n={c} actual={w/c:.3f}')
