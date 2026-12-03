import { getTicketPlan, settleHistory, ticketTotal } from "../lib/ticketFormat";
import { useState } from "react";
import { GradeBadge, MarkBadge, RankBadge } from "./Badges";
import TimelineStepper from "./TimelineStepper";
import { formatDateTime, formatYen } from "../lib/format";
import ContrastBoard from "./ContrastBoard";

const VIEWS = [
  { key: "entries", label: "出馬表＆能力ゲージ" },
  { key: "bets", label: "買い目＆結果" },
  { key: "info", label: "収集情報＆メモ" },
];

export default function RaceDetailSheet({ race, onClose }) {
  const [view, setView] = useState("entries");
  if (!race) return null;

  return (
    <div className="fixed inset-0 z-40 flex items-end justify-center bg-black/60" onClick={onClose}>
      <div
        className="safe-bottom max-h-[86vh] w-full max-w-md overflow-y-auto rounded-t-2xl border-t border-white/10 bg-surface"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 bg-surface px-4 pt-3 pb-2">
          <div className="mx-auto mb-2 h-1 w-10 rounded-full bg-white/15" />
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1.5">
              <GradeBadge grade={race.grade} />
              <h2 className="truncate text-[16px] font-bold text-slate-50">{race.race_name}</h2>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="flex h-8 w-8 items-center justify-center rounded-full bg-surface-light text-slate-300"
              aria-label="閉じる"
            >
              ✕
            </button>
          </div>
          <p className="num mt-1 text-[11px] text-slate-500">
            {race.basho || "開催地不明"}{race.race_number ? `${race.race_number}R` : ""} ・ {formatDateTime(race.post_time)}発走 ・ race_id {race.race_id ?? "不明"}
          </p>

          <div className="scrollbar-none mt-2 flex gap-1.5 overflow-x-auto">
            {VIEWS.map((v) => (
              <button
                key={v.key}
                type="button"
                onClick={() => setView(v.key)}
                className={`shrink-0 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${
                  view === v.key ? "border-emerald bg-emerald/15 text-emerald" : "border-white/10 text-slate-400"
                }`}
                style={{ minHeight: 32 }}
              >
                {v.label}
              </button>
            ))}
          </div>
        </div>

        <div className="px-4 pb-6 pt-1">
          {view === "entries" && <EntriesView race={race} />}
          {view === "bets" && <BetsView race={race} />}
          {view === "info" && <InfoView race={race} />}
        </div>
      </div>
    </div>
  );
}

function EntriesView({ race }) {
  const entries = race.entries || [];
  if (entries.length === 0) {
    return <p className="py-6 text-center text-[12px] text-slate-500">出走馬データ未取得(予定/未確定)</p>;
  }
  const marked = entries.filter((e) => e.mark);
  return (
    <div className="space-y-2 pt-3">
      {marked.length === 0 && (
        <p className="rounded-lg border border-white/10 bg-surface-light px-2.5 py-2 text-[11px] text-slate-500">
          印未確定(予想データ未取得)。無い印は表示しません。
        </p>
      )}
      {entries.map((e) => (
        <div key={`${e.race_id}-${e.umaban}`} className="rounded-lg border border-white/10 bg-surface-light p-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="num flex h-7 w-7 items-center justify-center rounded-md border border-white/10 bg-surface text-[13px] font-bold">
                {e.umaban ?? "-"}
              </span>
              <span className="text-[13px] font-semibold text-slate-100">{e.horse_name || "馬名未取得"}</span>
              <MarkBadge mark={e.mark} />
              {!!e.is_second_fix && (
                <span className="rounded border border-sky-400/50 bg-sky-400/10 px-1.5 py-0.5 text-[10px] font-bold text-sky-300">
                  2着固定軸
                </span>
              )}
            </div>
            <RankBadge rank={e.rank_label} />
          </div>
          <div className="num mt-1.5 grid grid-cols-3 gap-2 text-[11px] text-slate-400">
            <Gauge label="1着突破力" value={e.model_prob} />
            <Stat label="人気" value={e.popularity ? `${e.popularity}人気` : "---"} />
            <Stat label="オッズ" value={e.odds ?? "---"} />
          </div>
          {e.theory && (e.theory.tag || e.theory.evidence || e.theory.falsification) && (
            <div className="mt-2 rounded-md border border-gold/20 bg-gold/5 p-2 text-[11px]">
              {e.theory.tag && <p className="font-semibold text-gold">{e.theory.tag}</p>}
              {e.theory.evidence && <p className="mt-0.5 text-slate-300">根拠: {e.theory.evidence}</p>}
              {e.theory.falsification && <p className="mt-0.5 text-slate-500">反証条件: {e.theory.falsification}</p>}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function Gauge({ label, value }) {
  const pct = value === null || value === undefined ? null : Math.round(value * 100);
  return (
    <div>
      <div className="flex items-center justify-between">
        <span className="text-slate-500">{label}</span>
        <span className="num font-bold text-slate-200">{pct === null ? "---" : `${pct}%`}</span>
      </div>
      <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-white/10">
        <div className="h-full rounded-full bg-gradient-to-r from-emerald to-gold" style={{ width: `${pct ?? 0}%` }} />
      </div>
    </div>
  );
}

function Stat({ label, value }) {
  return (
    <div>
      <div className="text-slate-500">{label}</div>
      <div className="num font-bold text-slate-200">{value}</div>
    </div>
  );
}

function BetsView({ race }) {
  const plan = getTicketPlan(race);
  const settlement = settleHistory(race, plan);
  const result = (race.bets_and_results ?? []).find((bet) => bet.settled && bet.finish_3);
  const finish = [result?.finish_1, result?.finish_2, result?.finish_3, result?.finish_4, result?.finish_5];
  for (const [index, number] of (race.final_ticket_odds?.finish ?? []).entries()) {
    if (parseInt(finish[index], 10) !== number) finish[index] = number;
  }
  const labels = { wide: 'ワイド', win: '単勝', place: '複勝', umaren: '馬連', trio: '3連複' };
  return (
    <>
      {race.final_status === "settled" && (
        <div className="rounded-lg border border-white/10 bg-surface-light p-3">
          <h4 className="mb-2 text-[12px] font-bold text-slate-200">予想と結果の対比</h4>
          <ContrastBoard race={race} detail />
        </div>
      )}
    <section className="space-y-3 pt-3">
      <h3 className="text-[13px] font-bold text-slate-200">AI買い目（仮想）</h3>
      {plan.locked_at && <p className="text-[11px] text-slate-400">ロック {new Intl.DateTimeFormat("ja-JP", { timeZone: "Asia/Tokyo", dateStyle: "short", timeStyle: "medium" }).format(new Date(plan.locked_at))}（JST）</p>}
      {race.provisional && <p className="text-[11px] text-gold">暫定版（未検証のパイプライン実地テスト）</p>}
      {plan.reason ? <p className="text-[12px] text-slate-400">{plan.reason}</p> : (
        <div className="overflow-x-auto">
          <table className="w-full whitespace-nowrap text-left text-[11px] text-slate-200">
            <thead className="text-slate-400"><tr>{['券種', '馬番', '単価', '点数', '小計'].map((label) => <th key={label} scope="col" className="px-1 py-2">{label}</th>)}</tr></thead>
            <tbody>{plan.tickets.map(({ type, numbers, amount }) => (
              <tr key={type + ':' + numbers.join('-')} className="border-t border-white/10">
                <td className="px-1 py-2">{labels[type]}</td><td className="px-1">{numbers.join('－')}</td>
                <td className="px-1">{formatYen(amount)}</td><td className="px-1">1</td><td className="px-1">{formatYen(amount)}</td>
              </tr>
            ))}</tbody>
            <tfoot><tr className="border-t border-white/10 font-bold"><th scope="row" colSpan={3} className="px-1 py-2">合計</th><td className="px-1">{plan.tickets.length}</td><td className="px-1">{formatYen(ticketTotal(plan.tickets))}</td></tr></tfoot>
          </table>
        </div>
      )}
      <h3 className="text-[13px] font-bold text-slate-200">精算結果</h3>
      {settlement.reason ? <p className="text-[12px] text-slate-400">{settlement.reason}</p> : (
        <div className="num grid grid-cols-3 gap-2 text-[11px]">
          <Stat label="投資" value={formatYen(settlement.stake)} />
          <Stat label="払戻" value={formatYen(settlement.payout)} />
          <Stat label="損益" value={formatYen(settlement.profit)} />
        </div>
      )}
      {finish.some(Boolean) && <p className="num text-[11px] text-slate-400">確定: {finish.flatMap((value, index) => value ? [(index + 1) + '着' + value] : []).join(' / ')}</p>}
      {race.final_ticket_odds?.source && <a className="text-[11px] underline" href={race.final_ticket_odds.source} target="_blank" rel="noreferrer">{race.stream_id === "LOCAL" ? "確定払戻（地方）" : "JRA確定払戻"}</a>}
    </section>
    </>
  );
}

function InfoView({ race }) {
  const notes = race.notes || [];
  return (
    <div className="space-y-3 pt-3">
      <div className="rounded-lg border border-white/10 bg-surface-light p-3">
        <h4 className="text-[12px] font-bold text-slate-200">タイムライン</h4>
        <div className="mt-2">
          <TimelineStepper steps={race.timeline || []} />
        </div>
      </div>
      <div className="rounded-lg border border-white/10 bg-surface-light p-3">
        <h4 className="text-[12px] font-bold text-slate-200">race_notes(収集情報・答え合わせメモ)</h4>
        {notes.length === 0 ? (
          <p className="mt-2 text-[11px] text-slate-500">メモなし</p>
        ) : (
          <ul className="mt-2 space-y-1.5 text-[11px] text-slate-400">
            {notes.map((n) => (
              <li key={n.id}>・{n.note_text}</li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
