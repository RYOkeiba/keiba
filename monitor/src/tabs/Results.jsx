import { Card, Title, Num, FrameChip, HitStamp, TagChip, RaceHeader, RaceMeta, Empty } from '../ui.jsx'
import { hitLabel } from '../lib.js'

export default function Results({ data, onOpenRace }) {
  return (
    <div className="space-y-3" data-testid="tab-results">
      <Title>戦績(予想 vs 結果・自己分析)</Title>
      <p className="rounded-lg bg-navy-800 p-2 text-[11px] text-slate-400">バックテスト。三連単は払戻を取得済みのレースだけ精算し、未取得は「未精算」と表示します。</p>
      {data.results.length === 0 && <Empty>確定した戦績がまだありません</Empty>}
      {data.results.map((p) => {
        const d = data.races[p.race_id]
        const top = d.entries.find((e) => e.ability === 'S')
        const podium = [...d.entries].filter((e) => e.finish_position >= 1 && e.finish_position <= 3).sort((a, b) => a.finish_position - b.finish_position)
        return (
          <Card key={p.race_id} data-testid="race-card">
            <button type="button" onClick={() => onOpenRace(p.race_id)} className="block w-full min-h-[44px] text-left">
              <RaceHeader race={d.race} stage="backtest" />
              <RaceMeta race={d.race} />
              {top && (
                <p className="mt-1.5 flex items-center gap-1.5 text-[12px] min-w-0">
                  <span className="shrink-0 text-gold-400 font-extrabold">◎</span><FrameChip draw={top.draw} num={top.umaban} />
                  <span className="min-w-0 truncate">{top.horse_name}</span>
                  <Num className="shrink-0 text-slate-300">→ {top.finish_position ? `${top.finish_position}着` : '着外'}</Num>
                  <Num className="shrink-0 text-[10px] text-slate-500">({top.popularity ?? '—'}人気)</Num>
                </p>
              )}
              <ol className="mt-1.5 flex flex-wrap gap-x-2 gap-y-1">
                {podium.map((e) => (
                  <li key={e.umaban} className="flex items-center gap-1 text-[11px] text-slate-300 min-w-0"><Num className="text-slate-500">{e.finish_position}着</Num><FrameChip draw={e.draw} num={e.umaban} /></li>
                ))}
              </ol>
              <div className="mt-2 flex flex-wrap items-center gap-2" data-testid="bet-results">
                {d.bets.map((b) => (
                  <span key={b.type} className="flex items-center gap-1 text-[11px] text-slate-300">{b.type}<HitStamp label={hitLabel(b)} /></span>
                ))}
              </div>
              {d.postmortem && (
                <div className="mt-2 flex flex-wrap gap-1.5" data-testid="postmortem-tags">
                  {d.postmortem.tags.map((t) => <TagChip key={t} tag={t} />)}
                </div>
              )}
            </button>
          </Card>
        )
      })}
    </div>
  )
}
