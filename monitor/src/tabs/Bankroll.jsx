import { useState } from 'react'
import { Card, Title, Num, Empty } from '../ui.jsx'
import { fmtYen, fmtPct } from '../lib.js'

function Chart({ series }) {
  if (!series.length) return <Empty>推移データがありません</Empty>
  const W = 320, H = 150, P = 6
  const vs = series.map((s) => s.v)
  const lo = Math.min(0, ...vs), hi = Math.max(0, ...vs)
  const span = hi - lo || 1
  const x = (i) => P + (i * (W - 2 * P)) / Math.max(1, series.length - 1)
  const y = (v) => H - P - ((v - lo) / span) * (H - 2 * P)
  const pts = series.map((s, i) => `${x(i).toFixed(1)},${y(s.v).toFixed(1)}`).join(' ')
  const last = series[series.length - 1]
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="block w-full" role="img" aria-label="資産推移(バックテスト)" data-testid="bankroll-chart">
      <line x1={P} x2={W - P} y1={y(0)} y2={y(0)} stroke="#475569" strokeDasharray="3 3" />
      <polyline points={`${P},${y(0)} ${pts} ${W - P},${y(0)}`} fill={last.v < 0 ? 'rgba(244,63,94,0.12)' : 'rgba(16,185,129,0.12)'} stroke="none" />
      <polyline points={pts} fill="none" stroke={last.v < 0 ? '#FB7185' : '#34D399'} strokeWidth="2" strokeLinejoin="round" />
      <circle cx={x(series.length - 1)} cy={y(last.v)} r="3" fill="#F5C451" />
      <text x={P} y={12} fontSize="9" fill="#94A3B8">{series[0].d}</text>
      <text x={W - P} y={12} fontSize="9" fill="#94A3B8" textAnchor="end">{last.d}</text>
    </svg>
  )
}

export default function Bankroll({ data }) {
  const [scope, setScope] = useState('backtest')
  const b = data.bankroll
  const k = b.kpi
  const maxM = Math.max(1, ...b.by_month.map((m) => Math.abs(m.profit)))
  return (
    <div className="space-y-3" data-testid="tab-bankroll">
      <Title>収支</Title>
      <div className="grid grid-cols-2 gap-1 rounded-xl bg-navy-800 p-1" role="tablist" aria-label="収支の範囲">
        {[['backtest', 'バックテスト'], ['live', '実戦']].map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={scope === id} onClick={() => setScope(id)} data-testid={`scope-${id}`}
            className={`min-h-[44px] rounded-lg text-[13px] font-bold ${scope === id ? 'bg-emerald-500 text-navy-900' : 'text-slate-300'}`}>{label}</button>
        ))}
      </div>
      {scope === 'live' ? (
        <Card data-testid="live-panel"><Title>実戦(本番仮想投資)</Title>
          <Empty>未連携です。実戦の収支は本番側(data/races)で管理されており、このモニターには取り込んでいません。バックテストの数字を実戦の成績として読まないでください。</Empty>
        </Card>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-2" data-testid="kpi-grid">
            {[['総収支', fmtYen(k.profit, true), k.profit < 0 ? 'text-rose-400' : 'text-emerald-400'], ['回収率', fmtPct(k.roi), 'text-gold-400'],
              ['賭け金', fmtYen(k.stake), 'text-slate-100'], ['払戻', fmtYen(k.payout), 'text-slate-100']].map(([l, v, c]) => (
              <Card key={l}><p className="text-[10px] text-slate-400">{l}</p><Num className={`block truncate text-[18px] font-extrabold ${c}`}>{v}</Num></Card>
            ))}
          </div>
          <Card><Title>資産推移(累積損益)</Title><Chart series={b.series} /></Card>
          <Card data-testid="by-ticket"><Title>券種別</Title>
            <ul className="space-y-2">
              {Object.entries(b.by_ticket).map(([t, v]) => (
                <li key={t} className="flex items-center gap-2 text-[12px] min-w-0">
                  <span className="w-12 shrink-0 font-bold">{t}</span>
                  <Num className="shrink-0 text-slate-400 w-14 text-right">{v.n}件</Num>
                  <Num className="shrink-0 w-14 text-right text-gold-400">{fmtPct(v.roi)}</Num>
                  <Num className={`min-w-0 flex-1 truncate text-right ${v.profit < 0 ? 'text-rose-400' : 'text-emerald-400'}`}>{fmtYen(v.profit, true)}</Num>
                </li>
              ))}
            </ul>
          </Card>
          <Card data-testid="by-month"><Title>月別</Title>
            <ul className="space-y-1.5">
              {b.by_month.map((m) => (
                <li key={m.m} className="flex items-center gap-2 text-[11px] min-w-0">
                  <Num className="w-12 shrink-0 text-slate-400">{m.m.slice(2)}</Num>
                  <span className="relative h-3 min-w-0 flex-1 rounded bg-navy-900">
                    <span className={`absolute top-0 h-3 rounded ${m.profit < 0 ? 'right-1/2 bg-rose-400/70' : 'left-1/2 bg-emerald-400/70'}`} style={{ width: `${(Math.abs(m.profit) / maxM) * 50}%` }} />
                    <span className="absolute left-1/2 top-0 h-3 w-px bg-slate-500" />
                  </span>
                  <Num className={`w-20 shrink-0 text-right ${m.profit < 0 ? 'text-rose-400' : 'text-emerald-400'}`}>{fmtYen(m.profit, true)}</Num>
                </li>
              ))}
            </ul>
          </Card>
          <p className="text-[10px] text-slate-500">{b.note}</p>
        </>
      )}
    </div>
  )
}
