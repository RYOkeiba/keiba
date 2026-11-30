import { WAKU_COLORS, GRADE_COLORS, RANK_COLORS } from "../lib/format";

export function WakuBadge({ waku, umaban }) {
  const c = WAKU_COLORS[waku];
  if (!c) {
    return (
      <span className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-white/10 bg-surface-light text-[13px] font-bold num text-slate-200">
        {umaban ?? "-"}
      </span>
    );
  }
  return (
    <span
      className="inline-flex h-7 w-7 items-center justify-center rounded-md text-[13px] font-bold num ring-1"
      style={{ backgroundColor: c.bg, color: c.fg, ["--tw-ring-color"]: c.ring }}
    >
      {umaban ?? "-"}
    </span>
  );
}

export function GradeBadge({ grade }) {
  const cls = GRADE_COLORS[grade] || "text-slate-400 border-slate-500/40 bg-slate-500/10";
  return (
    <span className={`rounded-full border px-2 py-0.5 text-[11px] font-bold tracking-wide ${cls}`}>
      {grade || "等級不明"}
    </span>
  );
}

export function RankBadge({ rank }) {
  if (!rank) {
    return <span className="text-[11px] text-slate-500">未算出</span>;
  }
  return (
    <span className={`inline-flex h-6 w-6 items-center justify-center rounded-full border border-white/10 bg-surface-light text-[12px] font-extrabold ${RANK_COLORS[rank] || "text-slate-300"}`}>
      {rank}
    </span>
  );
}

export function MarkBadge({ mark }) {
  if (!mark) return null;
  const isTop = mark === "◎";
  return (
    <span
      className={`inline-flex h-6 w-6 items-center justify-center rounded-full text-[13px] font-bold ${
        isTop ? "bg-gold text-navy" : "bg-surface-light text-slate-200 border border-white/10"
      }`}
    >
      {mark}
    </span>
  );
}

export function HitStamp({ hit }) {
  if (hit === null || hit === undefined) return null;
  return hit ? (
    <span className="rotate-[-6deg] rounded border-2 border-gold px-2 py-0.5 text-[11px] font-black tracking-widest text-gold">
      HIT
    </span>
  ) : (
    <span className="rotate-[-6deg] rounded border-2 border-slate-500 px-2 py-0.5 text-[11px] font-black tracking-widest text-slate-500">
      MISS
    </span>
  );
}
