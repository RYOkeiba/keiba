import json,collections,statistics as S
rows={}
for l in open('/tmp/claude-0/evo/ledger.jsonl',encoding='utf-8'):
    r=json.loads(l); rows[r['individual_id']]=r
snap=json.load(open('/tmp/claude-0/evo/snapshot.json'))
seg={r['race_id']:r['segment'] for r in snap['races']}
nh={r['race_id']:len(r['horses']) for r in snap['races']}
def pr(ind): return {x['race_id']:x for x in rows[ind]['per_race']}
base=pr('ind-01')
def diff_table(ind):
    g=pr(ind); d=[(rid, g[rid]['log_loss']-base[rid]['log_loss']) for rid in base]
    out={}
    for name,key in (('segment',lambda r: seg[r]),('頭数帯',lambda r: '~11' if nh[r]<=11 else ('12-14' if nh[r]<=14 else '15~'))):
        grp=collections.defaultdict(list)
        for rid,dv in d: grp[key(rid)].append(dv)
        out[name]={k:(len(v), round(S.mean(v),5)) for k,v in sorted(grp.items())}
    return round(S.mean([x for _,x in d]),5), out
for ind in ['ind-05','ind-10','ind-08','ind-06','ind-07']:
    m,o=diff_table(ind); print(ind,'mean diff vs ind-01',m,o)
# horse-level: is the winner in model's top1 / top3 ?
top=collections.Counter()
for rid,x in base.items():
    top['n']+=1
print('races',len(base))
