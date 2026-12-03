import RaceCard from "../components/RaceCard";
import TimelineStepper from "../components/TimelineStepper";

export default function TimelineTab({ races, pipelineHealth, onOpenRace, now }) {
  const upcoming = [...races]
    .filter((r) => r.final_status !== "settled")
    .sort((a, b) => (a.post_time || "9999").localeCompare(b.post_time || "9999"));

  return (
    <div className="space-y-4 px-4 py-4">
      <section>
        <h2 className="mb-2 text-[13px] font-bold text-slate-300">対象レース予定</h2>
        {upcoming.length === 0 ? (
          <p className="text-[12px] text-slate-500">現在、対象レースの予定はありません(discoveryは6時間ごとに巡回)。</p>
        ) : (
          <div className="space-y-2">
            {upcoming.map((r) => (
              <RaceCard key={(r.stream_id ?? 'JRA') + ':' + r.race_id} race={r} onOpen={onOpenRace} now={now} />
            ))}
          </div>
        )}
      </section>

      {upcoming[0] && (
        <section className="rounded-xl border border-white/10 bg-surface p-3">
          <h2 className="mb-2 text-[13px] font-bold text-slate-300">
            直近レースの処理タイムライン ・ {upcoming[0].race_name}
          </h2>
          <TimelineStepper steps={upcoming[0].timeline} />
        </section>
      )}

      <section className="rounded-xl border border-white/10 bg-surface p-3">
        <h2 className="mb-2 text-[13px] font-bold text-slate-300">自動パイプライン稼働状況</h2>
        <div className="flex items-center justify-between text-[12px]">
          <span className="text-slate-400">ml_pipeline collection dispatcher</span>
          <span
            className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${
              pipelineHealth?.status === "ok" && pipelineHealth?.last_conclusion === "success"
                ? "bg-emerald/15 text-emerald"
                : "bg-slate-500/15 text-slate-400"
            }`}
          >
            {pipelineHealth?.status === "ok" ? pipelineHealth.last_conclusion : "未確認"}
          </span>
        </div>
        {pipelineHealth?.last_run_at && (
          <p className="num mt-1 text-[11px] text-slate-500">最終実行: {pipelineHealth.last_run_at}</p>
        )}
        {pipelineHealth?.note && <p className="mt-1 text-[11px] text-slate-500">{pipelineHealth.note}</p>}
      </section>
    </div>
  );
}
