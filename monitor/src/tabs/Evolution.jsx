import { useState } from 'react'
import { Card, Title, Num, TagChip, DepthBadge } from '../ui.jsx'

const MARK = { x: ['✕', 'text-rose-400'], o: ['○', 'text-emerald-400'], '!': ['!', 'text-gold-400'], '…': ['…', 'text-slate-400'] }
const STATUS = { proposed: '提案中', shadow_testing: 'シャドウ検証中', promoted: '昇格済み', rejected: '却下' }

export default function Evolution({ data }) {
  const [skillTab, setSkillTab] = useState('acquired')
  const ev = data.evolution
  const au = ev.autonomous
  const [open, setOpen] = useState(null)
  return (
    <div className="space-y-3" data-testid="tab-evolution">
      <Title>進化(AI世代 Lv.{data.hud.ai_level.generation})</Title>
      <Card><Title>AI進化年表</Title>
        <ol className="space-y-2" data-testid="chronicle">
          {ev.chronicle.map((c) => {
            const [m, col] = MARK[c.mark] || MARK['…']
            return (
              <li key={c.gen} className="flex items-start gap-2 min-w-0">
                <span className="w-9 shrink-0 text-[11px] font-extrabold text-gold-400 tabular-nums" data-num="1">#{c.gen}</span>
                <span className={`w-4 shrink-0 text-center font-extrabold ${col}`}>{m}</span>
                <span className="min-w-0 flex-1 text-[12px]"><span className="font-bold">{c.title}</span><span className="block break-words text-[11px] text-slate-400">{c.outcome}</span></span>
              </li>
            )
          })}
        </ol>
      </Card>
      <Card data-testid="skills"><Title>スキル図鑑</Title>
        <div className="mb-2 grid grid-cols-2 gap-1 rounded-lg bg-navy-900 p-1" role="tablist">
          {[['acquired', '獲得'], ['sealed', '封印']].map(([id, l]) => (
            <button key={id} type="button" role="tab" aria-selected={skillTab === id} onClick={() => setSkillTab(id)} data-testid={`skill-${id}`}
              className={`min-h-[44px] rounded-md text-[12px] font-bold ${skillTab === id ? (id === 'acquired' ? 'bg-emerald-500 text-navy-900' : 'bg-slate-500 text-white') : 'text-slate-300'}`}>{l}({ev.skills[id].length})</button>
          ))}
        </div>
        <ul className="space-y-1.5">
          {ev.skills[skillTab].map((s) => (
            <li key={s.name} className={`rounded-lg border px-2 py-1.5 min-w-0 ${skillTab === 'acquired' ? 'border-emerald-500/40 bg-emerald-500/10' : 'border-slate-500/40 bg-slate-500/10'}`}>
              <p className="truncate text-[12px] font-bold">{skillTab === 'acquired' ? '✦ ' : '⛔ '}{s.name}</p>
              <p className="break-words text-[11px] text-slate-400">{s.desc}</p>
            </li>
          ))}
        </ul>
      </Card>
      <Card data-testid="generations"><Title>世代間比較(平均 ROI−基準)</Title>
        <div className="grid grid-cols-[1fr_auto_auto_auto] gap-x-2 gap-y-1 text-[11px] items-center">
          <span className="text-slate-500">世代</span><span className="text-slate-500 text-right">#8</span><span className="text-slate-500 text-right">#10</span><span className="text-slate-500 text-right">#11</span>
          {ev.generations.map((g) => (
            <div key={g.gen} className="contents">
              <span className="min-w-0 truncate" title={g.note}>{g.gen}</span>
              <Num className="text-right">{g.n8}</Num><Num className="text-right">{g.n10}</Num><Num className="text-right">{g.n11}</Num>
            </div>
          ))}
        </div>
        <p className="mt-1 text-[10px] text-slate-500">出典: PDCA_LOG.md。旧評価は勝ちラベルの欠陥で楽観的でした。</p>
      </Card>
      <Card data-testid="autonomous-panel" className="border-gold-400/40"><Title>AI自律提案(自己分析から自動起票)</Title>
        <p className="mb-2 rounded-lg bg-navy-900 p-2 text-[11px] text-slate-300">{au.gate}</p>
        <p className="mb-2 text-[11px] text-slate-400" data-testid="depth-rule">深度の判定規則: <Num>{au.rule}</Num>{au.rule === 'v3' ? '(窓内3回+二項検定 p≤1e-4)' : ''}。引き上げ済みの条件: <Num>{au.depth_ledger.length}</Num>件</p>
        {au.saturated && <p className="mb-2 text-[11px] text-amber-300">⚠ 全{au.depth_ledger.length}条件が収集深度Lv.3に到達(過去データではしきい値が緩すぎて条件を区別できていません)。</p>}
        <p className="mb-1 text-[11px] font-bold text-gold-400">新属性仮説(進化バックログ)</p>
        <ul className="space-y-1.5" data-testid="backlog">
          {au.backlog.map((b) => (
            <li key={b.key} className="rounded-lg border border-navy-600 p-2 min-w-0">
              <button type="button" onClick={() => setOpen(open === b.key ? null : b.key)} aria-expanded={open === b.key} className="flex w-full min-h-[44px] items-center gap-2 text-left">
                <span className="min-w-0 flex-1 truncate text-[12px] font-bold">{b.title.replace('新属性仮説: ', '')}</span>
                <Num className="shrink-0 text-[11px] text-slate-400">{b.evidence_count}件</Num>
                <span className="shrink-0 rounded bg-navy-600 px-1.5 py-0.5 text-[10px]">{STATUS[b.status]}</span>
              </button>
              {open === b.key && (
                <div className="mt-1 space-y-1.5 text-[11px] text-slate-300">
                  <p className="break-words">{b.hypothesis}</p>
                  <div className="flex flex-wrap gap-1">{b.source_tags.map((t) => <TagChip key={t} tag={t} />)}</div>
                  <p className="text-slate-400">昇格ゲート: リーク監査 {b.leak_audit_passed ? '✓' : '✕'}・ガードレール {b.guardrail_passed ? '✓' : '✕'}・オーナー承認 {b.owner_approved ? '✓' : '✕'}</p>
                </div>
              )}
            </li>
          ))}
        </ul>
        <p className="mb-1 mt-3 text-[11px] font-bold text-gold-400">収集深度の引き上げ履歴(直近)</p>
        <ul className="space-y-1" data-testid="depth-history">
          {au.depth_history.map((h, i) => (
            <li key={i} className="flex items-center gap-2 text-[11px] min-w-0">
              <DepthBadge level={h.to_lv} /><span className="min-w-0 flex-1 truncate">{h.condition_key}</span><Num className="shrink-0 text-slate-500">Lv.{h.from_lv}→{h.to_lv}</Num>
            </li>
          ))}
        </ul>
      </Card>
      <Card><Title>診断タグの内訳(バックテスト全体)</Title>
        <ul className="space-y-1">
          {Object.entries(ev.tag_counts).map(([t, n]) => (
            <li key={t} className="flex items-center gap-2 min-w-0"><span className="min-w-0 flex-1"><TagChip tag={t} /></span><Num className="shrink-0 text-[12px]">{n}</Num></li>
          ))}
        </ul>
      </Card>
    </div>
  )
}
