import { MarkBadge } from "./Badges";
import { finishOf } from "../lib/ticketFormat";

// 予想(◎○▲★△)と確定着順(1〜3着)を左右に並べ、的中した馬（予想のうち3着内の馬）を示す。表示専用。
export default function ContrastBoard({ race, detail = false }) {
  const finish = finishOf(race);
  const entries = race.entries || [];
  const byUmaban = new Map(entries.map((e) => [e.umaban, e]));
  const predicted = entries
    .filter((e) => e.mark)
    .sort((a, b) => "◎○▲★△".indexOf(a.mark) - "◎○▲★△".indexOf(b.mark))
    .slice(0, 5);
  const top3 = new Set(finish ?? []);

  if (!finish) {
    return <p className="text-[11px] text-slate-500">着順データなし（対比できません）</p>;
  }

  return (
    <div className="grid grid-cols-2 gap-2 text-[11px]">
      <div className="min-w-0 rounded-md bg-surface-light p-1.5">
        <p className="mb-1 font-bold text-slate-300">予想</p>
        <ul className="space-y-1">
          {predicted.map((e) => {
            const hit = top3.has(e.umaban);
            return (
              <li key={e.umaban} className={`flex min-w-0 items-center gap-1 rounded px-1 py-0.5 ${hit ? "bg-emerald/15 ring-1 ring-emerald/50" : ""}`}>
                <MarkBadge mark={e.mark} />
                <span className="num text-slate-400">{e.umaban}</span>
                <span className="min-w-0 truncate text-slate-200">{e.horse_name || "馬名未取得"}</span>
                {hit && <span className="ml-auto shrink-0 text-[10px] font-bold text-emerald">的中</span>}
              </li>
            );
          })}
        </ul>
        {predicted.length === 0 && <p className="text-slate-500">予想データなし</p>}
      </div>
      <div className="min-w-0 rounded-md bg-surface-light p-1.5">
        <p className="mb-1 font-bold text-slate-300">結果（着順）</p>
        <ul className="space-y-1">
          {finish.map((umaban, i) => {
            const e = byUmaban.get(umaban);
            const mark = e?.mark;
            return (
              <li key={umaban} className={`flex min-w-0 items-center gap-1 rounded px-1 py-0.5 ${mark ? "bg-emerald/15 ring-1 ring-emerald/50" : ""}`}>
                <span className="num w-6 shrink-0 font-bold text-gold">{i + 1}着</span>
                <span className="num text-slate-400">{umaban}</span>
                <span className="min-w-0 truncate text-slate-200">{e?.horse_name || `${umaban}番`}</span>
                {mark && <span className="ml-auto shrink-0"><MarkBadge mark={mark} /></span>}
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
