import { useState } from 'react'
import Companion from './Companion.jsx'
import { Num } from './ui.jsx'
import { countdown, fmtYen, fmtPct } from './lib.js'

const DOT = { done: 'bg-emerald-400', running: 'bg-emerald-400 animate-pulse', active: 'bg-gold-400', waiting: 'bg-slate-400', todo: 'bg-navy-600' }
const STATE = { done: '完了', running: '稼働中', active: '進行中', waiting: '待機中', todo: '未着手' }

export default function Hud({ data, now, onOpenRace }) {
  const [open, setOpen] = useState(false)
  const hud = data.hud
  const a = data.agent_status
  const nr = hud.next_race
  const cd = nr ? countdown(nr.post_time, now) : null
  const profit = hud.backtest.profit
  return (
    <header className="sticky top-0 z-30 bg-navy-900/95 backdrop-blur border-b border-navy-600/60" data-testid="hud">
      <div className="flex items-center gap-2 px-3 pt-2 min-w-0">
        <span className="shrink-0 rounded-md bg-gold-400 px-2 py-1 text-[12px] font-extrabold text-navy-900 tabular-nums" data-testid="ai-level" data-num="1">{hud.ai_level.label}</span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-[11px] text-slate-400">{hud.ai_level.title}・{hud.backtest.label}</p>
          <p className="flex items-baseline gap-2 min-w-0">
            <Num className={`text-[18px] font-extrabold ${profit < 0 ? 'text-rose-400' : 'text-emerald-400'}`} data-testid="hud-pl">{fmtYen(profit, true)}</Num>
            <Num className="text-[12px] text-slate-300" data-testid="hud-roi">ROI {fmtPct(hud.backtest.roi)}</Num>
          </p>
        </div>
        {nr && (
          <button type="button" onClick={() => onOpenRace(nr.race_id)} className="shrink-0 min-h-[44px] max-w-[132px] rounded-lg bg-navy-800 border border-navy-600 px-2 text-right" data-testid="hud-next" aria-label="次走の詳細">
            <span className="block truncate text-[10px] text-slate-400">次走 {nr.race_name}</span>
            <Num className="block text-[13px] font-bold text-emerald-300" data-testid="countdown">{cd.text}</Num>
          </button>
        )}
      </div>
      <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-controls="companion-pop"
        className="flex w-full min-h-[56px] items-center gap-2 px-3 py-1.5 text-left" data-testid="companion-bubble">
        <span className="shrink-0"><Companion expression={a.expression} size={44} /></span>
        <span className="relative min-w-0 flex-1 rounded-xl rounded-tl-sm bg-navy-800 border border-emerald-500/40 px-2.5 py-1.5">
          <span className="block text-[10px] font-bold text-emerald-300">{a.name}・{a.role}</span>
          <span className="line-clamp-2 text-[12px] leading-snug text-slate-100" data-testid="companion-message">{a.message}</span>
        </span>
        <span className="shrink-0 text-slate-400 text-[11px]" aria-hidden="true">{open ? '▲' : '▼'}</span>
      </button>
      {open && (
        <div id="companion-pop" role="region" aria-label="相棒クロードの詳細" className="mx-3 mb-2 max-h-[46vh] overflow-y-auto rounded-xl bg-navy-800 border border-navy-600 p-3" data-testid="companion-popover">
          <div className="mb-2 flex items-center gap-2">
            <div className="h-2 flex-1 rounded-full bg-navy-600 overflow-hidden"><div className="h-full rounded-full bg-emerald-400" style={{ width: `${Math.round(a.progress * 100)}%` }} data-testid="progress-fill" /></div>
            <Num className="text-[11px] text-slate-300">{Math.round(a.progress * 100)}%</Num>
          </div>
          <ul className="space-y-1.5" data-testid="agent-steps">
            {a.steps.map((s) => (
              <li key={s.id} className="flex items-start gap-2 min-w-0">
                <span className={`mt-1 h-2.5 w-2.5 shrink-0 rounded-full ${DOT[s.state]}`} />
                <span className="min-w-0 flex-1 text-[12px]"><span className="font-bold">{s.label}</span><span className="ml-1 text-[10px] text-slate-400">{STATE[s.state]}</span>
                  <span className="block break-words text-[11px] text-slate-400">{s.detail}</span></span>
              </li>
            ))}
          </ul>
          {a.last_postmortem && (
            <p className="mt-2 rounded-lg bg-navy-900 p-2 text-[11px] text-slate-300 break-words" data-testid="companion-postmortem">
              <span className="font-bold text-gold-400">直近の自己分析</span>　{a.last_postmortem.race}({a.last_postmortem.date}): {a.last_postmortem.tags.join('・')}。{a.last_postmortem.summary}
            </p>
          )}
          {a.saturation_warning && <p className="mt-2 text-[11px] text-amber-300">⚠ 収集深度の引き上げが全条件でLv.3に飽和しています(しきい値の見直し候補)。</p>}
        </div>
      )}
    </header>
  )
}
