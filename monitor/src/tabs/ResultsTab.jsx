import { useMemo, useState } from "react";
import RaceCard from "../components/RaceCard";
import FilterChips from "../components/FilterChips";

const FILTERS = [
  { key: "all", label: "すべて" },
  { key: "grade", label: "重賞" },
  { key: "hit", label: "的中" },
  { key: "second_fix", label: "2着固定" },
  { key: "notes", label: "メモあり" },
];

export default function ResultsTab({ races, onOpenRace, now }) {
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");

  const results = useMemo(() => {
    return [...races]
      .filter((r) => r.final_status === "settled")
      .sort((a, b) => (b.post_time || "").localeCompare(a.post_time || ""));
  }, [races]);

  const filtered = useMemo(() => {
    return results.filter((r) => {
      if (filter === "grade" && !r.grade) return false;
      if (filter === "hit") {
        const bet = r.bets_and_results.find((b) => b.source === "production" || b.source === "owner_provided");
        if (!bet || !bet.hit) return false;
      }
      if (filter === "second_fix" && !r.entries.some((e) => e.is_second_fix)) return false;
      if (filter === "notes" && (!r.notes || r.notes.length === 0)) return false;
      if (query.trim()) {
        const q = query.trim();
        const haystack = [
          r.race_name,
          ...(r.entries || []).map((e) => e.horse_name),
          ...(r.notes || []).map((n) => n.note_text),
        ]
          .filter(Boolean)
          .join(" ");
        if (!haystack.includes(q)) return false;
      }
      return true;
    });
  }, [results, filter, query]);

  return (
    <div className="pb-2">
      <div className="px-4 pt-4">
        <h2 className="mb-2 text-[13px] font-bold text-slate-300">過去結果＆答え合わせ</h2>
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="レース名・馬名・メモで検索"
          className="w-full rounded-lg border border-white/10 bg-surface px-3 py-2 text-[13px] text-slate-100 placeholder:text-slate-500 focus:border-emerald focus:outline-none"
          style={{ minHeight: 40 }}
        />
      </div>
      <FilterChips options={FILTERS} active={filter} onChange={setFilter} />
      <div className="space-y-2 px-4">
        {filtered.length === 0 ? (
          <p className="py-6 text-center text-[12px] text-slate-500">条件に一致する結果がありません。</p>
        ) : (
          filtered.map((r) => <RaceCard key={(r.stream_id ?? 'JRA') + ':' + r.race_id} race={r} onOpen={onOpenRace} now={now} showSettlement />)
        )}
      </div>
    </div>
  );
}
