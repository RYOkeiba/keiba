// レース一覧の共通カード。Timeline / Picks / Results で同じ見た目を使う。
export function markLine(race) {
  const marks = ["◎", "○", "▲", "★"];
  return marks
    .map((m) => {
      const e = (race.entries ?? []).find((x) => x.mark === m);
      return e ? `${m}${e.horse_name ?? ""}` : null;
    })
    .filter(Boolean)
    .join(" ");
}

export default function RaceCard({ race, right, onOpen }) {
  return (
    <button
      type="button"
      onClick={() => onOpen?.(race)}
      className="block w-full rounded-xl border border-white/10 bg-surface px-3 py-2.5 text-left"
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="num text-[11px] text-slate-400">
          {race.race_date} {race.post_time ? String(race.post_time).slice(11, 16) : ""} {race.basho}
          {race.race_number ? `${race.race_number}R` : ""}
        </span>
        <span className="flex gap-1">
          {race.stream_id === "LOCAL" && (
            <span className="rounded bg-gold/15 px-1.5 py-0.5 text-[10px] font-bold text-gold">地方</span>
          )}
          {race.grade && <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] font-bold">{race.grade}</span>}
          {race.provisional && <span className="rounded bg-sky-400/15 px-1.5 py-0.5 text-[10px] font-bold text-sky-300">暫定</span>}
        </span>
      </div>
      <h3 className="mt-0.5 text-[15px] font-bold">{race.race_name}</h3>
      <div className="mt-0.5 flex items-baseline justify-between gap-2">
        <span className="truncate text-[12px] text-slate-300">{markLine(race)}</span>
        {right}
      </div>
    </button>
  );
}
