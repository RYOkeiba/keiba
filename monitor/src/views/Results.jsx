import { useState } from "react";
import RaceCard from "../components/RaceCard";
import RaceSheet from "../components/RaceSheet";
import { settleHistory } from "../lib/ticketFormat";
import { formatYen } from "../lib/format";

export default function Results({ data }) {
  const [open, setOpen] = useState(null);
  const races = [...(data.results ?? [])].sort((a, b) => String(b.post_time ?? "").localeCompare(String(a.post_time ?? "")));
  if (races.length === 0) return <p className="text-[13px] text-slate-500">戦績はありません</p>;
  return (
    <div className="space-y-2">
      {races.map((r) => {
        const s = settleHistory(r);
        const right = typeof s.stake === "number" ? (
          <span className={`num text-[12px] ${s.profit > 0 ? "text-emerald" : s.profit < 0 ? "text-red-400" : "text-slate-400"}`}>
            {s.skipped ? "見送り" : `${formatYen(s.profit)}`}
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
