import { useState } from "react";
import AlphaFactoryCard from "../components/AlphaFactoryCard";
import { judgmentBadgeClass } from "../lib/format";

function GenerationCard({ gen }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-xl border border-white/10 bg-surface p-3">
      <button type="button" className="w-full text-left" onClick={() => setOpen((v) => !v)} style={{ minHeight: 44 }}>
        <div className="flex items-start justify-between gap-2">
          <h3 className="text-[13px] font-bold leading-snug text-slate-100">{gen.heading}</h3>
          <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-bold ${judgmentBadgeClass(gen.judgment)}`}>
            {gen.judgment}
          </span>
        </div>
        <p className="mt-1 line-clamp-2 text-[11px] text-slate-500">{gen.excerpt}</p>
      </button>
      {open && (
        <div className="num mt-2 grid grid-cols-3 gap-2 border-t border-white/10 pt-2 text-[11px]">
          <Metric label="採用True" value={gen.metrics.adopted_true !== null ? `${gen.metrics.adopted_true}/${gen.metrics.tests_total}` : "---"} />
          <Metric label="ROI言及" value={gen.metrics.first_roi_pct_mentioned !== null ? `${gen.metrics.first_roi_pct_mentioned}%` : "---"} />
          <Metric label="PDCA#" value={gen.pdca_numbers.join(",") || "---"} />
        </div>
      )}
    </div>
  );
}

function Metric({ label, value }) {
  return (
    <div>
      <div className="text-slate-500">{label}</div>
      <div className="font-bold text-slate-200">{value}</div>
    </div>
  );
}

function SkillCard({ skill, sealed }) {
  return (
    <div className={`rounded-lg border p-2.5 ${sealed ? "border-coral/30 bg-coral/5" : "border-emerald/30 bg-emerald/5"}`}>
      <div className="flex items-center gap-1.5">
        <span className={`text-[11px] font-bold ${sealed ? "text-coral" : "text-emerald"}`}>
          {sealed ? "封印" : "獲得"}
        </span>
        <h4 className="text-[12px] font-bold text-slate-100">{skill.title}</h4>
      </div>
      <p className="mt-1 text-[11px] text-slate-400">{skill.description}</p>
      <p className="mt-1 text-[10px] text-slate-600">出典: {skill.source}</p>
    </div>
  );
}

export default function EvolutionTab({ evolution, alphaFactory }) {
  const [compareA, setCompareA] = useState(0);
  const [compareB, setCompareB] = useState(Math.max(0, (evolution?.generations?.length || 1) - 1));
  if (!evolution) return null;
  const gens = evolution.generations;

  const genA = gens[compareA];
  const genB = gens[compareB];
  const diff = (key) => {
    const a = genA?.metrics?.[key];
    const b = genB?.metrics?.[key];
    if (a === null || a === undefined || b === null || b === undefined) return "比較不可(ログ記述が定型外)";
    const d = b - a;
    return `${a} → ${b}(${d >= 0 ? "+" : ""}${d})`;
  };

  return (
    <div className="space-y-4 px-4 py-4">
      <AlphaFactoryCard summary={alphaFactory} />
      <section>
        <h2 className="mb-2 text-[13px] font-bold text-slate-300">AI進化タイムライン</h2>
        <div className="space-y-2">
          {gens.map((g, i) => (
            <GenerationCard key={i} gen={g} />
          ))}
        </div>
      </section>

      <section>
        <h2 className="mb-2 text-[13px] font-bold text-slate-300">獲得スキル(Active)</h2>
        <div className="space-y-2">
          {evolution.active_skills.map((s, i) => (
            <SkillCard key={i} skill={s} />
          ))}
        </div>
      </section>

      <section>
        <h2 className="mb-2 text-[13px] font-bold text-slate-300">封印スキル(Sealed)</h2>
        <div className="space-y-2">
          {evolution.sealed_skills.map((s, i) => (
            <SkillCard key={i} skill={s} sealed />
          ))}
        </div>
      </section>

      <section className="rounded-xl border border-white/10 bg-surface p-3">
        <h2 className="mb-2 text-[13px] font-bold text-slate-300">世代間比較</h2>
        <div className="grid grid-cols-2 gap-2">
          <select
            value={compareA}
            onChange={(e) => setCompareA(Number(e.target.value))}
            className="rounded-md border border-white/10 bg-surface-light px-2 py-2 text-[12px] text-slate-200"
            style={{ minHeight: 40 }}
          >
            {gens.map((g, i) => (
              <option key={i} value={i}>{g.heading.slice(0, 20)}</option>
            ))}
          </select>
          <select
            value={compareB}
            onChange={(e) => setCompareB(Number(e.target.value))}
            className="rounded-md border border-white/10 bg-surface-light px-2 py-2 text-[12px] text-slate-200"
            style={{ minHeight: 40 }}
          >
            {gens.map((g, i) => (
              <option key={i} value={i}>{g.heading.slice(0, 20)}</option>
            ))}
          </select>
        </div>
        <div className="num mt-3 space-y-1.5 text-[12px]">
          <div className="flex justify-between"><span className="text-slate-500">採用True</span><span className="text-slate-200">{diff("adopted_true")}</span></div>
          <div className="flex justify-between"><span className="text-slate-500">検定数</span><span className="text-slate-200">{diff("tests_total")}</span></div>
          <div className="flex justify-between"><span className="text-slate-500">ROI言及(%)</span><span className="text-slate-200">{diff("first_roi_pct_mentioned")}</span></div>
        </div>
      </section>

      {evolution.todo?.length > 0 && (
        <section className="rounded-xl border border-white/10 bg-surface p-3">
          <h2 className="mb-2 text-[13px] font-bold text-slate-300">次にやるべきこと</h2>
          <ul className="space-y-1 text-[12px] text-slate-400">
            {evolution.todo.map((t, i) => (
              <li key={i}>・{t}</li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
