import { FRAME, GRADE_STYLE, ABILITY_W, ABILITY_COLOR, DEPTH_STYLE, TAG_STYLE } from './lib.js'

export const Card = ({ children, className = '', ...p }) => (
  <section className={`rounded-xl bg-navy-800 border border-navy-600/60 p-3 ${className}`} {...p}>{children}</section>
)
export const Title = ({ children, right }) => (
  <div className="flex items-center justify-between gap-2 mb-2 min-w-0">
    <h2 className="text-[13px] font-bold tracking-wide text-gold-400 truncate">{children}</h2>
    {right}
  </div>
)
export const Num = ({ children, className = '', ...p }) => (
  <span className={`tabular-nums ${className}`} data-num="1" {...p}>{children}</span>
)
export const GradeBadge = ({ grade }) =>
  grade ? <span className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-extrabold ${GRADE_STYLE[grade] || 'bg-slate-500 text-white'}`}>{grade}</span> : null
export const DepthBadge = ({ level }) => (
  <span className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-extrabold tabular-nums ${DEPTH_STYLE[level] || DEPTH_STYLE[1]}`} data-testid="depth-badge" data-num="1">Depth Lv.{level}</span>
)
export const StageBadge = ({ stage }) => (
  <span className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold ${stage === 'upcoming' ? 'bg-emerald-500/20 text-emerald-300' : 'bg-navy-600 text-slate-300'}`}>
    {stage === 'upcoming' ? '予定' : 'バックテスト'}
  </span>
)
// 枠番カラーの馬番チップ(draw=枠番、numは馬番)
export const FrameChip = ({ draw, num }) => {
  const [bg, fg] = FRAME[draw] || ['#334155', '#FFFFFF']
  return (
    <span className="shrink-0 inline-flex h-7 w-7 items-center justify-center rounded text-[13px] font-extrabold tabular-nums border border-black/20"
      style={{ background: bg, color: fg }} data-testid="frame-chip" data-draw={draw ?? ''} data-num="1">{num}</span>
  )
}
export const AbilityBar = ({ ability }) => (
  <div className="flex items-center gap-1 w-[64px] shrink-0" title={`能力 ${ability || '—'}`} data-testid="ability-bar">
    <span className="w-3 text-[11px] font-extrabold" style={{ color: ABILITY_COLOR[ability] || '#64748B' }}>{ability || '—'}</span>
    <span className="h-1.5 flex-1 rounded-full bg-navy-600 overflow-hidden">
      <span className="block h-full rounded-full" style={{ width: `${ABILITY_W[ability] || 0}%`, background: ABILITY_COLOR[ability] || '#64748B' }} />
    </span>
  </div>
)
export const TagChip = ({ tag }) => (
  <span className={`inline-block max-w-full truncate rounded-full border px-2 py-0.5 text-[10px] font-bold ${TAG_STYLE[tag] || 'bg-slate-500/20 text-slate-300 border-slate-400/40'}`}>{tag}</span>
)
export const HitStamp = ({ label }) => {
  const style = label === 'HIT' ? 'border-emerald-400 text-emerald-300 rotate-[-6deg]' : label === 'MISS' ? 'border-slate-500 text-slate-400' : 'border-slate-600 text-slate-500 border-dashed'
  return <span className={`inline-block rounded border-2 px-1.5 py-0.5 text-[10px] font-extrabold tracking-wider ${style}`} data-testid="hit-stamp" data-hit={label}>{label}</span>
}
export const Empty = ({ children }) => <p className="rounded-lg border border-dashed border-navy-600 p-3 text-center text-[12px] text-slate-400">{children}</p>

export const RaceHeader = ({ race, stage }) => (
  <div className="flex items-center gap-1.5 min-w-0">
    <GradeBadge grade={race.grade} />
    <span className="min-w-0 flex-1 truncate text-[14px] font-bold">{race.race_name}</span>
    <StageBadge stage={stage} />
  </div>
)
export const RaceMeta = ({ race }) => (
  <p className="mt-0.5 truncate text-[11px] text-slate-400">
    <Num>{race.race_date.slice(5).replace('-', '/')}</Num> {race.basho}<Num>{race.race_no}</Num>R・{race.surface === 'turf' ? '芝' : race.surface === 'dirt' ? 'ダート' : '—'}<Num>{race.distance_m}</Num>m
  </p>
)
