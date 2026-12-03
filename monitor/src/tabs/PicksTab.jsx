import RaceCard from "../components/RaceCard";

export default function PicksTab({ races, onOpenRace, now }) {
  const picks = [...races].sort((a, b) => (a.post_time || "9999").localeCompare(b.post_time || "9999"));
  return (
    <div className="px-4 py-4">
      <h2 className="mb-2 text-[13px] font-bold text-slate-300">今週の予想＆買い目</h2>
      {picks.length === 0 ? (
        <p className="text-[12px] text-slate-500">現在、予想・買い目が確定しているレースはありません。</p>
      ) : (
        <div className="space-y-2">
          {picks.map((r) => (
            <RaceCard key={(r.stream_id ?? 'JRA') + ':' + r.race_id} race={r} onOpen={onOpenRace} now={now} />
          ))}
        </div>
      )}
    </div>
  );
}
