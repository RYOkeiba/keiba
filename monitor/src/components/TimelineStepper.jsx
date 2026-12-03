import { formatDateTime } from "../lib/format";

const STEP_ICONS = {
  scouting: "🔭",
  feature_training: "🧬",
  final_workout: "🏋",
  bet_lock: "🎯",
  post: "🏁",
  settlement: "💰",
};

export default function TimelineStepper({ steps }) {
  // steps は未着のレース（地方の骨格レコード等）では undefined になり得る。白画面にしない。
  const list = steps ?? [];
  if (list.length === 0) {
    return <p className="text-[12px] text-slate-500">処理履歴未着</p>;
  }
  return (
    <ol className="space-y-0">
      {list.map((s, i) => {
        const isLast = i === list.length - 1;
        return (
          <li key={s.step} className="relative flex gap-3 pb-5 last:pb-0">
            {!isLast && (
              <span
                className={`absolute left-[15px] top-7 h-full w-[2px] ${
                  s.status === "done" ? "bg-emerald/60" : "bg-white/10"
                }`}
              />
            )}
            <span
              className={`z-10 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border text-[14px] ${
                s.status === "done"
                  ? "border-emerald bg-emerald/20 text-emerald"
                  : s.status === "in_progress"
                  ? "border-gold bg-gold/10 text-gold pulse-dot"
                  : "border-white/15 bg-surface text-slate-500"
              }`}
            >
              {s.status === "done" ? "✓" : STEP_ICONS[s.step] || "•"}
            </span>
            <div className="flex-1 pt-0.5">
              <div className="flex items-center justify-between gap-2">
                <span
                  className={`text-[13px] font-semibold ${
                    s.status === "done" ? "text-slate-100" : s.status === "in_progress" ? "text-gold" : "text-slate-400"
                  }`}
                >
                  {s.label}
                </span>
                <span className="text-[11px] text-slate-500">
                  {s.status === "done" ? "完了" : s.status === "in_progress" ? "進行中" : "予定"}
                </span>
              </div>
              {s.scheduled_at && (
                <p className="num mt-0.5 text-[11px] text-slate-500">
                  {s.scheduled_at.startsWith("20") ? formatDateTime(s.scheduled_at) : s.scheduled_at}
                </p>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
