import { formatYen, formatPct, formatCountdown } from "../lib/format";

const CONDITION_STYLES = {
  絶好調: "text-gold",
  好調: "text-emerald",
  不調: "text-coral",
  データ不足: "text-slate-500",
};

export default function Hud({ hud }) {
  if (!hud) return null;
  const profitPositive = (hud.total_profit ?? 0) >= 0;
  return (
    <header className="sticky top-0 z-30 border-b border-white/10 bg-navy/95 px-4 pt-[max(0.6rem,env(safe-area-inset-top))] pb-2 backdrop-blur">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="rounded-md border border-gold/50 bg-gold/10 px-2 py-0.5 text-[12px] font-extrabold text-gold">
            {hud.ai_level}
          </span>
          <span className={`text-[11px] font-bold ${CONDITION_STYLES[hud.condition_badge] || "text-slate-400"}`}>
            {hud.condition_badge}
          </span>
        </div>
        <div className="text-right">
          <div className="text-[10px] text-slate-400">案Fの戦績（再精算）</div>
          <div className={`num text-[15px] font-extrabold ${profitPositive ? "text-emerald" : "text-coral"}`}>
            {formatYen(hud.total_profit)}
          </div>
          <div className="num text-[11px] text-slate-400">ROI {formatPct(hud.roi_pct)}</div>
          {hud.legacy_total_profit !== undefined && hud.legacy_total_profit !== null && (
            <div className="num text-[10px] text-slate-500">旧方式 {formatYen(hud.legacy_total_profit)} / ROI {formatPct(hud.legacy_roi_pct)}</div>
          )}
        </div>
      </div>
      <div className="mt-1.5 flex items-center gap-1.5 overflow-hidden rounded-md bg-surface/60 px-2 py-1 text-[11px] text-slate-300">
        {hud.next_race ? (
          <>
            <span className="shrink-0 text-gold">▶</span>
            <span className="truncate font-semibold text-slate-100">{hud.next_race.race_name}</span>
            <span className="shrink-0 text-slate-500">・{hud.next_race.current_phase_label}</span>
            <span className="num ml-auto shrink-0 font-bold text-gold">
              {formatCountdown(hud.next_race.countdown_seconds)}
            </span>
          </>
        ) : (
          <span className="text-slate-500">次の目標レースは未確定です</span>
        )}
      </div>
    </header>
  );
}
