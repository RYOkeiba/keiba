import { useEffect, useState, useCallback } from 'react'
import Hud from './Hud.jsx'
import RaceSheet from './RaceSheet.jsx'
import Timeline from './tabs/Timeline.jsx'
import Picks from './tabs/Picks.jsx'
import Results from './tabs/Results.jsx'
import Bankroll from './tabs/Bankroll.jsx'
import Evolution from './tabs/Evolution.jsx'

const TABS = [['timeline', '進行', '⏱'], ['picks', '予想', '🎯'], ['results', '戦績', '🏆'], ['bankroll', '収支', '💰'], ['evolution', '進化', '🧬']]

export default function App() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [tab, setTab] = useState('timeline')
  const [sheet, setSheet] = useState(null)
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    fetch('./dashboard_data.json').then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json() }).then(setData).catch((e) => setError(String(e)))
    const t = setInterval(() => setNow(new Date()), 30000)
    return () => clearInterval(t)
  }, [])
  const openRace = useCallback((id) => setSheet(id), [])
  if (error) return <p className="p-4 text-rose-300" data-testid="load-error">データを読み込めませんでした: {error}</p>
  if (!data) return <p className="p-4 text-slate-400" data-testid="loading">読み込み中…</p>
  const detail = sheet ? data.races[sheet] : null
  return (
    <div className="mx-auto min-h-screen w-full max-w-[480px] bg-navy-900 text-slate-100" data-testid="app">
      <Hud data={data} now={now} onOpenRace={openRace} />
      <main className="px-3 pb-[88px] pt-3">
        {tab === 'timeline' && <Timeline data={data} now={now} onOpenRace={openRace} />}
        {tab === 'picks' && <Picks data={data} onOpenRace={openRace} />}
        {tab === 'results' && <Results data={data} onOpenRace={openRace} />}
        {tab === 'bankroll' && <Bankroll data={data} />}
        {tab === 'evolution' && <Evolution data={data} />}
        <p className="mt-4 text-[10px] leading-snug text-slate-500" data-testid="disclaimer">{data.meta.disclaimer}</p>
      </main>
      <nav className="fixed bottom-0 left-1/2 z-40 w-full max-w-[480px] -translate-x-1/2 border-t border-navy-600 bg-navy-900/95 backdrop-blur pb-[env(safe-area-inset-bottom)]" aria-label="メインナビ">
        <ul className="grid grid-cols-5">
          {TABS.map(([id, label, icon]) => (
            <li key={id}>
              <button type="button" onClick={() => setTab(id)} aria-current={tab === id ? 'page' : undefined} data-testid={`nav-${id}`}
                className={`flex min-h-[56px] w-full flex-col items-center justify-center gap-0.5 text-[11px] font-bold ${tab === id ? 'text-emerald-400' : 'text-slate-400'}`}>
                <span className="text-[18px] leading-none" aria-hidden="true">{icon}</span>{label}
                {tab === id && <span className="h-0.5 w-6 rounded bg-gold-400" />}
              </button>
            </li>
          ))}
        </ul>
      </nav>
      {detail && <RaceSheet detail={detail} onClose={() => setSheet(null)} />}
    </div>
  )
}
