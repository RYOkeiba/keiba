import { Card, Title, Num, GradeBadge, DepthBadge, StageBadge, Empty, RaceMeta } from '../ui.jsx'
import { countdown, fmtMonthDayTime } from '../lib.js'

const DEPTH_ITEMS = {
  1: '標準(出馬表・オッズ・馬体重)',
  2: '前後半3F・PCI・当日馬場バイアス・騎手コース別2〜3着率・15分前時系列オッズ',
  3: '内外トラックバイアス・調教評価・三連単2着付け合成オッズ監視',
}
const DOT = { done: 'bg-emerald-400', running: 'bg-emerald-400', active: 'bg-gold-400', waiting: 'bg-slate-400', todo: 'bg-navy-600' }

export default function Timeline({ data, now, onOpenRace }) {
  const a = data.agent_status
  return (
    <div className="space-y-3" data-testid="tab-timeline">
      <Title>今後のレース予定</Title>
      {data.timeline.length === 0 && <Empty>出走登録済みの予定レースはまだありません</Empty>}
      {data.timeline.map((t) => (
        <Card key={t.race_id} data-testid="race-card">
          <button type="button" onClick={() => onOpenRace(t.race_id)} className="block w-full min-h-[44px] text-left">
            <div className="flex items-center gap-1.5 min-w-0">
              <GradeBadge grade={t.grade} />
              <span className="min-w-0 flex-1 truncate text-[15px] font-bold">{t.race_name}</span>
              <DepthBadge level={t.depth_level} />
            </div>
            <RaceMeta race={t} />
            <p className="mt-1 text-[11px] text-emerald-300"><Num>{fmtMonthDayTime(t.post_time)}</Num> 発走・<Num>{countdown(t.post_time, now).text}</Num></p>
            <p className="mt-1 text-[11px] text-slate-400">{t.note}</p>
          </button>
          <div className="mt-2 border-t border-navy-600/60 pt-2">
            <p className="mb-1 text-[11px] font-bold text-gold-400">逆算タイムライン(収集の予定時刻)</p>
            <ol className="relative space-y-1.5 border-l border-navy-600 pl-3" data-testid="phase-list">
              {t.phases.map((p) => {
                const c = countdown(p.at, now)
                return (
                  <li key={p.id} className="relative min-w-0">
                    <span className={`absolute -left-[17px] top-1 h-2.5 w-2.5 rounded-full ${c.past ? 'bg-slate-500' : 'bg-emerald-400'}`} />
                    <p className="flex items-baseline justify-between gap-2 text-[12px] min-w-0">
                      <span className="min-w-0 truncate">{p.label}</span>
                      <Num className="shrink-0 text-[11px] text-slate-300">{fmtMonthDayTime(p.at)}</Num>
                    </p>
                    <p className="text-[10px] text-slate-500">{c.past ? '予定時刻を経過' : c.text}</p>
                  </li>
                )
              })}
            </ol>
            <p className="mt-2 text-[11px] font-bold text-gold-400">現在の収集計画(<Num>Depth Lv.{t.depth_level}</Num>)</p>
            <p className="text-[10px] text-slate-500">✓=収集の仕組みが実装済み(出走予定の属性は出馬表の公開後に計算)、×=未実装</p>
            <ul className="mt-1 space-y-0.5" data-testid="plan-list">
              {t.plan.map((i) => (
                <li key={i.id} className="flex items-start gap-1.5 text-[11px] min-w-0">
                  <span className={`shrink-0 ${i.status === 'implemented' ? 'text-emerald-400' : 'text-slate-500'}`}>{i.status === 'implemented' ? '✓' : '×'}</span>
                  <span className="min-w-0 break-words text-slate-300">{i.label}{i.status !== 'implemented' && <span className="ml-1 text-amber-300">(未実装)</span>}</span>
                </li>
              ))}
            </ul>
          </div>
        </Card>
      ))}
      <Card data-testid="pipeline-card">
        <Title right={<StageBadge stage="upcoming" />}>自動パイプライン稼働状況</Title>
        <ul className="space-y-2">
          {a.steps.map((s) => (
            <li key={s.id} className="flex items-start gap-2 min-w-0">
              <span className={`mt-1 h-2.5 w-2.5 shrink-0 rounded-full ${DOT[s.state]}`} />
              <span className="min-w-0 flex-1 text-[12px]"><span className="font-bold">{s.label}</span>
                <span className="block break-words text-[11px] text-slate-400">{s.detail}</span></span>
            </li>
          ))}
        </ul>
      </Card>
      <Card>
        <Title>収集深度(Depth)とは</Title>
        <ul className="space-y-1 text-[11px] text-slate-300">
          {[1, 2, 3].map((l) => <li key={l} className="flex gap-2 min-w-0"><DepthBadge level={l} /><span className="min-w-0 break-words">{DEPTH_ITEMS[l]}</span></li>)}
        </ul>
        <p className="mt-2 text-[10px] text-slate-500">深度は自己分析(二項検定つき)の結果に基づいて自動で引き上げられ、深度に応じた収集計画が自動で切り替わります。出走予定レースの属性は出馬表の公開後に計算されます。調教評価はデータ源が無く未実装です。</p>
      </Card>
    </div>
  )
}
