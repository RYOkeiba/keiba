import Stepper from "./Stepper";
import { getTicketPlan, settleHistory, finishOf, hitKindOf, torigamiAnalysis } from "../lib/ticketFormat";
import { formatYen } from "../lib/format";

export default function RaceSheet({ race, onClose }) {
  if (!race) return null;
  const plan = getTicketPlan(race);
  const settlement = settleHistory(race, plan);
  const finish = finishOf(race);
  const entries = [...(race.entries ?? [])].sort((a, b) => (a.horse_number ?? 0) - (b.horse_number ?? 0));
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/60" onClick={onClose}>
      <div
        className="max-h-[88vh] w-full max-w-lg overflow-y-auto rounded-t-2xl border border-white/10 bg-navy p-4"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-2">
          <div>
            <p className="num text-[11px] text-slate-400">
              {race.race_date} {race.basho}
              {race.race_number ? `${race.race_number}R` : ""} {race.grade ?? ""} {race.surface ?? ""}{race.distance_m ? `${race.distance_m}m` : ""}
              {race.stream_id === "LOCAL" ? " ・ 地方" : ""}
            </p>
            <h2 className="text-lg font-bold">{race.race_name}</h2>
          </div>
          <button type="button" aria-label="閉じる" onClick={onClose} className="rounded-full border border-white/15 px-2.5 py-1 text-sm">✕</button>
        </div>

        <h3 className="mt-4 text-[13px] font-bold text-slate-300">処理履歴</h3>
        <div className="mt-2"><Stepper steps={race.timeline} /></div>

        <h3 className="mt-4 text-[13px] font-bold text-slate-300">出馬表＆能力ゲージ</h3>
        {entries.length === 0 ? (
          <p className="mt-1 text-[12px] text-slate-500">出走馬未着</p>
        ) : (
          <table className="mt-1 w-full text-[13px]">
            <tbody>
              {entries.map((e) => (
                <tr key={e.horse_number} className="border-b border-white/5">
                  <td className="num py-1 pr-2 text-slate-400">{e.horse_number}</td>
                  <td className="py-1 pr-2 font-bold text-gold">{e.mark ?? ""}</td>
                  <td className="py-1">{e.horse_name ?? ""}</td>
                  <td className="py-1 text-right text-[12px] text-slate-400">{e.jockey ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        <h3 className="mt-4 text-[13px] font-bold text-slate-300">買い目＆結果</h3>
        {finish && <p className="num mt-1 text-[12px] text-slate-400">確定着順: {finish.join(" → ")}</p>}
        {plan.tickets ? (
          <table className="mt-1 w-full text-[13px]">
            <tbody>
              {plan.tickets.map((t, i) => (
                <tr key={i} className="border-b border-white/5">
                  <td className="py-1">{t.label ?? t.type}</td>
                  <td className="num py-1 text-right">{formatYen(t.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="mt-1 text-[12px] text-slate-500">{plan.reason ?? "買い目なし"}</p>
        )}
        {typeof settlement.stake === "number" ? (
          <div className="num mt-2 flex gap-4 text-[13px]">
            <span>投資 {formatYen(settlement.stake)}</span>
            <span>払戻 {formatYen(settlement.payout)}</span>
            <span className={settlement.profit >= 0 ? "text-emerald" : "text-red-400"}>損益 {formatYen(settlement.profit)}</span>
          </div>
        ) : (
          <p className="mt-2 text-[12px] text-slate-500">{settlement.reason ?? ""}</p>
        )}
        {(() => {
          const kind = hitKindOf(race);
          if (!kind) return null;
          const label = kind === "hit" ? "的中" : kind === "torigami" ? "トリガミ（的中したが払戻が投資未満）" : "不的中";
          const cls = kind === "hit" ? "text-emerald" : kind === "torigami" ? "text-amber-300" : "text-slate-400";
          const ana = kind === "torigami" ? torigamiAnalysis(race) : null;
          return (
            <div className="mt-2 text-[12px]">
              <p className={`font-bold ${cls}`}>判定: {label}</p>
              {ana && (
                <div className="mt-1 space-y-1 text-slate-300">
                  <p>的中した買い目: {ana.hits.map((h) => `${h.label}（${formatYen(h.amount)} × ${h.odds} = ${formatYen(h.payout)}）`).join("、")}</p>
                  <p>回収率 {ana.roi_pct}%・不足 {formatYen(ana.shortfall)}。主因: 最も厚く張った的中買い目 {ana.cause.label}（{formatYen(ana.cause.amount)} × {ana.cause.odds}）の戻りが薄い。</p>
                  {ana.shift.possible ? (
                    <p>落としどころ（事後試算）: {ana.shift.from_label} から {ana.shift.to_label} へ {formatYen(ana.shift.amount)} 移すと払戻 {formatYen(ana.shift.payout_after)} になり、トリガミを回避できた。</p>
                  ) : ana.shift.single ? (
                    <p>落としどころ（事後試算）: 的中が1点のみで、配分の組み替えだけでは回避できない。この買い目に {formatYen(ana.shift.needed_stake)} あれば投資と同額まで戻った（実際は {formatYen(ana.shift.actual_stake)}）。</p>
                  ) : (
                    <p>落としどころ（事後試算）: 的中買い目の中での組み替えでは最大 {formatYen(ana.shift.max_payout ?? ana.payout)} までで、この着順ではトリガミを回避できなかった。</p>
                  )}
                </div>
              )}
            </div>
          );
        })()}
        {race.final_ticket_odds?.source && (
          <a className="mt-2 inline-block text-[11px] underline" href={race.final_ticket_odds.source} target="_blank" rel="noreferrer">
            {race.stream_id === "LOCAL" ? "確定払戻（地方）" : "JRA確定払戻"}
          </a>
        )}
      </div>
    </div>
  );
}
