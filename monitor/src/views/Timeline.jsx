import { useState } from "react";
import RaceCard from "../components/RaceCard";
import RaceSheet from "../components/RaceSheet";
import Stepper from "../components/Stepper";

export default function Timeline({ data, now }) {
  const [open, setOpen] = useState(null);
  const races = [...(data.timeline?.races ?? [])].sort((a, b) => String(b.post_time ?? "").localeCompare(String(a.post_time ?? "")));
  const upcoming = races.filter((r) => !r.final_status || r.final_status === "upcoming" || new Date(r.post_time) > now);
  const next = upcoming[upcoming.length - 1] ?? races[0];
  return (
    <div className="space-y-2">
      {next && (
        <section className="rounded-xl border border-white/10 bg-surface p-3">
          <h2 className="text-[13px] font-bold text-slate-300">直近レースの処理タイムライン ・ {next.race_name}</h2>
          <div className="mt-2"><Stepper steps={next.timeline} /></div>
        </section>
      )}
      {races.map((r) => (
        <RaceCard key={`${r.stream_id ?? "JRA"}:${r.race_id}`} race={r} onOpen={setOpen} />
      ))}
      <RaceSheet race={open} onClose={() => setOpen(null)} />
    </div>
  );
}
