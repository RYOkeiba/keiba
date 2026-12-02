import { GradeBadge, MarkBadge, HitStamp } from "./Badges";
import { stampFor } from "../lib/ticketFormat";
import { settleHistory } from "../lib/ticketFormat";
import { formatDateTime, formatCountdown, formatYen } from "../lib/format";
import ContrastBoard from "./ContrastBoard";

export default function RaceCard({ race, onOpen, now, showSettlement = false }) {
  // 印の序列は coordination/specs/output-format.md が正本(◎＞○＞▲＞★＞△)。
  const marks = (race.entries || [])
    .filter((e) => e.mark)
    .sort((a, b) => "◎○▲★△".indexOf(a.mark) - "◎○▲★△".indexOf(b.mark))
    .slice(0, 5);

  const settlement = showSettlement ? settleHistory(race) : null;
  const settled = race.final_status === "settled";
  // owner_provided(過去レースの部門記録補完)もHIT/MISS表示の対象にする。
  const countdownSec = race.post_time && now ? Math.round((new Date(race.post_time) - now) / 1000) : null;

  const cur = (race.timeline || []).find((s) => s.status !== "done") || race.timeline?.[race.timeline.length - 1];

  return (
    <button
      type="button"
      onClick={() => onOpen(race)}
      className="block w-full min-w-0 overflow-hidden rounded-xl border border-white/10 bg-surface p-3 text-left shadow-card active:scale-[0.99]"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
          <GradeBadge grade={race.grade} />
          <span className="num">{race.basho || "開催地不明"}{race.race_number ? `${race.race_number}R` : ""}</span>
          {race.source === "owner_provided" && (
            <span className="rounded border border-amber-400/40 bg-amber-400/10 px-1 py-0.5 text-[9px] font-bold text-amber-300">
              部門記録
            </span>
          )}
        </div>
        {settled ? (
          stampFor(race).skipped ? (
            <span className="rounded border border-slate-500 px-2 py-0.5 text-[10px] font-bold text-slate-400">見送り</span>
          ) : (
            <HitStamp hit={stampFor(race).hit} />
          )
        ) : (
          <span className="num text-[11px] font-bold text-gold">
            {countdownSec !== null ? formatCountdown(countdownSec) : "日程未定"}
          </span>
        )}
      </div>

      <h3 className="mt-1 truncate text-[15px] font-bold text-slate-50">{race.race_name}</h3>
      <p className="num mt-0.5 text-[11px] text-slate-500">
        {formatDateTime(race.post_time)} 発走
        {race.surface && race.distance_m ? ` ・ ${race.surface === "turf" ? "芝" : "ダ"}${race.distance_m}m` : ""}
      </p>

      {showSettlement && settled ? (
        <div className="mt-2">
          <ContrastBoard race={race} />
        </div>
      ) : marks.length > 0 ? (
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          {marks.map((m) => (
            <span key={m.umaban} className="flex min-w-0 items-center gap-1 rounded-md bg-surface-light px-1.5 py-0.5">
              <MarkBadge mark={m.mark} />
              <span className="max-w-[72px] truncate text-[11px] text-slate-300">{m.horse_name}</span>
            </span>
          ))}
        </div>
      ) : (
        <p className="mt-2 text-[11px] text-slate-500">
          {cur ? `現在: ${cur.label}(${cur.status === "done" ? "完了" : cur.status === "in_progress" ? "進行中" : "予定"})` : "進行状況データなし"}
        </p>
      )}
      {settlement && (
        <div className="mt-2 border-t border-white/10 pt-2 text-[11px] text-slate-300">
          {settlement.reason ? <p>{settlement.reason}</p> : (
            <div className="num grid grid-cols-3 gap-2">
              <span>投資 {formatYen(settlement.stake)}</span>
              <span>払戻 {formatYen(settlement.payout)}</span>
              <span>損益 {formatYen(settlement.profit)}</span>
            </div>
          )}
        </div>
      )}
    </button>
  );
}
