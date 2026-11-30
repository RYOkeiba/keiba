import { Card, Title, Num, FrameChip, AbilityBar, RaceHeader, RaceMeta, Empty } from '../ui.jsx'
import { MARK_STYLE } from '../lib.js'

export default function Picks({ data, onOpenRace }) {
  return (
    <div className="space-y-3" data-testid="tab-picks">
      <Title>予想(バックテスト・直近{data.picks.length}レース)</Title>
      <p className="rounded-lg bg-navy-800 p-2 text-[11px] text-slate-400">過去レースに対する検証用の予想です。実際の購入・本番の予想ではありません。</p>
      {data.timeline.map((t) => (
        <Card key={t.race_id} data-testid="race-card">
          <button type="button" onClick={() => onOpenRace(t.race_id)} className="block w-full min-h-[44px] text-left">
            <RaceHeader race={t} stage="upcoming" />
            <RaceMeta race={t} />
            <p className="mt-1 text-[12px] text-slate-300">出馬表・オッズの公開待ちのため、予想はまだありません。</p>
          </button>
        </Card>
      ))}
      {data.picks.length === 0 && <Empty>表示できる予想がありません</Empty>}
      {data.picks.map((p) => {
        const d = data.races[p.race_id]
        const ents = d.entries
        const marked = ents.filter((e) => ['◎', '○', '▲', '軸'].includes(e.mark)).sort((x, y) => '◎○▲軸'.indexOf(x.mark) - '◎○▲軸'.indexOf(y.mark))
        const top3 = [...ents].filter((e) => ['S', 'A'].includes(e.ability)).sort((x, y) => (y.model_prob ?? 0) - (x.model_prob ?? 0)).slice(0, 3)
        const tan = d.bets.find((b) => b.type === '単勝')
        const san = d.bets.find((b) => b.type === '三連単')
        return (
          <Card key={p.race_id} data-testid="race-card">
            <button type="button" onClick={() => onOpenRace(p.race_id)} className="block w-full min-h-[44px] text-left">
              <RaceHeader race={d.race} stage="backtest" />
              <RaceMeta race={d.race} />
              <div className="mt-2 grid grid-cols-2 gap-1.5" data-testid="marks">
                {marked.map((e) => (
                  <div key={e.umaban} className="flex items-center gap-1.5 min-w-0 rounded-lg bg-navy-900 px-1.5 py-1">
                    <span className={`w-4 shrink-0 text-center text-[14px] font-extrabold ${MARK_STYLE[e.mark]}`}>{e.mark}</span>
                    <FrameChip draw={e.draw} num={e.umaban} />
                    <span className="min-w-0 truncate text-[11px]">{e.horse_name}</span>
                  </div>
                ))}
              </div>
              <div className="mt-2 space-y-1">
                {top3.map((e) => (
                  <div key={e.umaban} className="flex items-center gap-2 min-w-0">
                    <FrameChip draw={e.draw} num={e.umaban} />
                    <span className="min-w-0 flex-1 truncate text-[11px] text-slate-300">{e.horse_name}</span>
                    <Num className="w-12 shrink-0 text-right text-[11px] text-slate-400">{e.model_prob != null ? `${(e.model_prob * 100).toFixed(1)}%` : '—'}</Num>
                    <AbilityBar ability={e.ability} />
                  </div>
                ))}
              </div>
              <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-slate-300">
                <span>推奨: 単勝◎ <Num>{tan?.combos?.[0]?.[0] ?? '—'}</Num>番・複勝◎</span>
                {san ? <span className="text-gold-400">三連単 <Num>{san.points}</Num>点・EV <Num>{san.ev ?? '—'}</Num></span> : <span className="text-slate-500">三連単は見送り(期待値フィルタ)</span>}
              </p>
            </button>
          </Card>
        )
      })}
    </div>
  )
}
