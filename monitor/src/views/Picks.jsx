import { useState } from "react";
import RaceCard from "../components/RaceCard";
import RaceSheet from "../components/RaceSheet";

export default function Picks({ data }) {
  const [open, setOpen] = useState(null);
  const races = [...(data.picks ?? [])].sort((a, b) => String(a.post_time ?? "").localeCompare(String(b.post_time ?? "")));
  if (races.length === 0) return <p className="text-[13px] text-slate-500">予想対象のレースはありません</p>;
  return (
    <div className="space-y-2">
      {races.map((r) => (
        <RaceCard key={`${r.stream_id ?? "JRA"}:${r.race_id}`} race={r} onOpen={setOpen} />
      ))}
      <RaceSheet race={open} onClose={() => setOpen(null)} />
    </div>
  );
}
