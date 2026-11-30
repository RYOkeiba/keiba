import { useEffect, useState } from 'react'
import { Num, FrameChip, AbilityBar, HitStamp, TagChip, GradeBadge, DepthBadge, Empty } from './ui.jsx'
import { hitLabel, fmtYen, fmtMonthDayTime } from './lib.js'
import { MARK_STYLE } from './lib.js'

const SECTIONS = [['entries', '出馬表・能力'], ['bets', '買い目・答え合わせ'], ['notes', '収集・自己分析']]

export default function RaceSheet({ detail, onClose }) {
  const [sec, setSec] = useState('entries')
  useEffect(() => {
    const h = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [onClose])
  const { race, entries, bets, postmortem, notes } = detail
  const upcoming = detail.stage === 'upcoming'
  const sorted = [...entries].sort((a, b) => (a.finish_position ?? 99) - (b.finish_position ?? 99) || a.umaban - b.umaban)
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center" data-testid="race-sheet-root">
      <button type="button" aria-label="閉じる" className="absolute inset-0 bg-black/60" onClick={onClose} data-testid="sheet-backdrop" />
      <div role="dialog" aria-modal="true" aria-label={`${race.race_name}の詳細`} className="relative flex max-h-[88vh] w-full max-w-[480px] flex-col rounded-t-2xl border border-navy-600 bg-navy-900" data-testid="race-sheet">
        <div className="flex items-center gap-2 border-b border-navy-600/60 px-3 pt-3 pb-2 min-w-0">
          <GradeBadge grade={race.grade} />
          <div className="min-w-0 flex-1">
            <p className="truncate text-[15px] font-bold">{race.race_name}</p>
            <p className="truncate text-[11px] text-slate-400"><Num>{race.race_date}</Num> {race.basho}<Num>{race.race_no}</Num>R・{race.surface === 'turf' ? '芝' : 'ダート'}<Num>{race.distance_m}</Num>m</p>
          </div>
          <DepthBadge level={race.depth_level} />
          <button type="button" onClick={onClose} className="min-h-[44px] min-w-[44px] shrink-0 rounded-lg bg-navy-800 text-[16px]" aria-label="閉じる" data-testid="sheet-close">✕</button>
        </div>
        <div className="grid grid-cols-3 gap-1 px-3 py-2" role="tablist" aria-label="詳細の切替">
          {SECTIONS.map(([id, l], i) => (
            <button key={id} type="button" role="tab" aria-selected={sec === id} onClick={() => setSec(id)} data-testid={`sheet-tab-${i + 1}`}
              className={`min-h-[44px] rounded-lg px-1 text-[11px] font-bold leading-tight ${sec === id ? 'bg-emerald-500 text-navy-900' : 'bg-navy-800 text-slate-300'}`}>{l}</button>
          ))}
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-4" data-testid={`sheet-section-${sec}`}>
          {sec === 'entries' && (upcoming ? <Empty>出走登録のみ確認済みです。出馬表・オッズの公開後に収集されます。</Empty> : (
            <ul className="space-y-1.5" data-testid="entry-list">
              {sorted.map((e) => (
                <li key={e.umaban} className="flex items-center gap-1.5 min-w-0 rounded-lg bg-navy-800 px-1.5 py-1.5">
                  <span className="w-6 shrink-0 text-center text-[11px] text-slate-400 tabular-nums" data-num="1">{e.finish_position ? `${e.finish_position}着` : '—'}</span>
                  <span className={`w-4 shrink-0 text-center text-[13px] font-extrabold ${MARK_STYLE[e.mark] || ''}`}>{e.mark === '空' ? '' : e.mark}</span>
                  <FrameChip draw={e.draw} num={e.umaban} />
                  <span className="min-w-0 flex-1"><span className="block truncate text-[12px] font-bold">{e.horse_name}</span>
                    <span className="block truncate text-[10px] text-slate-400">{e.jockey ?? '—'}・<Num>{e.popularity ?? '—'}</Num>人気・<Num>{e.odds ?? '—'}</Num>倍</span></span>
                  <AbilityBar ability={e.ability} />
                </li>
              ))}
            </ul>
          ))}
          {sec === 'bets' && (upcoming ? <Empty>未来レースの買い目・結果はありません。</Empty> : (
            <div className="space-y-2" data-testid="bet-list">
              {bets.length === 0 && <Empty>このレースの推奨買い目はありません</Empty>}
              {bets.map((b) => (
                <div key={b.type} className="rounded-lg bg-navy-800 p-2 min-w-0">
                  <div className="flex items-center gap-2"><span className="text-[13px] font-bold">{b.type}</span><Num className="text-[11px] text-slate-400">{b.points}点・{fmtYen(b.stake)}</Num>
                    {b.ev != null && <Num className="text-[11px] text-gold-400">EV {b.ev}</Num>}<span className="ml-auto"><HitStamp label={hitLabel(b)} /></span></div>
                  <p className="mt-1 break-words text-[11px] text-slate-300"><Num>{b.combos.slice(0, 8).map((c) => c.join('→')).join(' / ')}{b.combos.length > 8 ? ` …他${b.combos.length - 8}点` : ''}</Num></p>
                  <p className="mt-0.5 text-[11px] text-slate-400">払戻 <Num>{b.payout == null ? '未精算(払戻データ未取得)' : fmtYen(b.payout)}</Num></p>
                </div>
              ))}
            </div>
          ))}
          {sec === 'notes' && (
            <div className="space-y-2" data-testid="notes-section">
              {upcoming ? (
                <div className="rounded-lg bg-navy-800 p-2"><p className="text-[12px] font-bold text-gold-400">収集の予定(Depth Lv.{race.depth_level})</p>
                  <ul className="mt-1 space-y-0.5 text-[11px] text-slate-300" data-testid="sheet-plan">{(detail.plan || []).map((i) => <li key={i.id} className="flex gap-1.5 min-w-0"><span className={i.status === 'implemented' ? 'text-emerald-400' : 'text-slate-500'}>{i.status === 'implemented' ? '✓' : '×'}</span><span className="min-w-0 break-words">{i.label}{i.status !== 'implemented' && <span className="ml-1 text-amber-300">(未実装)</span>}</span></li>)}</ul>
                  {detail.notes.length === 0 && <p className="mt-1 text-[10px] text-slate-500">取得済みの収集データはまだありません。</p>}</div>
              ) : postmortem ? (
                <div className="rounded-lg bg-navy-800 p-2" data-testid="postmortem-box">
                  <p className="mb-1 text-[12px] font-bold text-gold-400">自己分析</p>
                  <div className="flex flex-wrap gap-1.5">{postmortem.tags.map((t) => <TagChip key={t} tag={t} />)}</div>
                  <p className="mt-1.5 break-words text-[12px] text-slate-200">{postmortem.summary}</p>
                  {postmortem.missing.length > 0 && (
                    <div className="mt-2"><p className="text-[11px] font-bold text-slate-300">不足していた情報属性</p>
                      <ul className="mt-0.5 space-y-0.5">{postmortem.missing.map((m) => <li key={m.name} className="flex items-center gap-1.5 text-[11px] text-slate-300 min-w-0"><DepthBadge level={m.level} /><span className="min-w-0 break-words">{m.name}</span></li>)}</ul></div>
                  )}
                  <p className="mt-2 text-[10px] text-slate-500">収集深度 <Num>Lv.{postmortem.depth_before}</Num>{postmortem.depth_after !== postmortem.depth_before && <> → <Num>Lv.{postmortem.depth_after}</Num>に引き上げ</>}</p>
                </div>
              ) : <Empty>自己分析はまだありません</Empty>}
              <div className="rounded-lg bg-navy-800 p-2"><p className="text-[12px] font-bold text-gold-400">メモ</p>
                {notes.length === 0 ? <p className="text-[11px] text-slate-500">メモはありません</p> : <ul className="mt-1 space-y-1">{notes.map((n, i) => <li key={i} className="break-words text-[11px] text-slate-300"><span className="mr-1 rounded bg-navy-600 px-1 text-[10px]">{n.kind}</span>{n.body}</li>)}</ul>}</div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
