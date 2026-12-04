import { useState } from "react";
import RaceCard from "../components/RaceCard";
import RaceSheet from "../components/RaceSheet";
import { settleHistory, hitKindOf } from "../lib/ticketFormat";
import { formatYen } from "../lib/format";

export default function Results({ data }) {
  const [open, setOpen] = useState(null);
  const races = [...(data.results ?? [])].sort((a, b) => String(b.post_time ?? "").localeCompare(String(a.post_time ?? "")));
  if (races.length === 0) return <p className="text-[13px] text-slate-500">戦績はありません</p>;
  return (
    <div className="space-y-2">
      {races.map((r) => {
        const s = settleHistory(r);
        const kind = hitKindOf(r);
        const badge = kind === "hit" ? <span className="rounded bg-emerald/20 px-1.5 py-0.5 text-[10px] font-bold text-emerald">的中</span>
          : kind === "torigami" ? <span className="rounded bg-amber-400/20 px-1.5 py-0.5 text-[10px] font-bold text-amber-300">トリガミ</span>
          : kind === "miss" ? <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] font-bold text-slate-400">不的中</span> : null;
        const right = typeof s.stake === "number" ? (
          <span className="flex items-center gap-1.5">
            {badge}
            <span className={`num text-[12px] ${s.profit > 0 ? "text-emerald" : s.profit < 0 ? "text-red-400" : "text-slate-400"}`}>
              {s.skipped ? "見送り" : `${formatYen(s.profit)}`}
            </span>
          </span>
        ) : (
          <span className="text-[12px] text-slate-500">{s.reason ?? ""}</span>
        );
        return <RaceCard key={`${r.stream_id ?? "JRA"}:${r.race_id}`} race={r} right={right} onOpen={setOpen} />;
      })}
      <RaceSheet race={open} onClose={() => setOpen(null)} />
    </div>
  );
}
