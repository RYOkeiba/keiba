import { useState } from "react";
import { formatYen } from "../lib/format";

export default function CumulativeChart({ series }) {
  const [active, setActive] = useState(null);
  if (!series || series.length === 0) {
    return <p className="py-6 text-center text-[12px] text-slate-500">まだ精算済みデータがありません。</p>;
  }

  const width = 320;
  const height = 120;
  const pad = 8;
  const values = series.map((p) => p.cumulative_profit);
  const min = Math.min(0, ...values);
  const max = Math.max(0, ...values);
  const range = max - min || 1;
  const stepX = series.length > 1 ? (width - pad * 2) / (series.length - 1) : 0;

  const points = series.map((p, i) => {
    const x = pad + stepX * i;
    const y = height - pad - ((p.cumulative_profit - min) / range) * (height - pad * 2);
    return { x, y, ...p };
  });
  const path = points.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
  const zeroY = height - pad - ((0 - min) / range) * (height - pad * 2);
  const activePoint = active !== null ? points[active] : null;

  return (
    <div className="relative">
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full" style={{ height: 140 }}>
        <line x1={pad} y1={zeroY} x2={width - pad} y2={zeroY} stroke="rgba(255,255,255,0.15)" strokeDasharray="3 3" />
        <path d={path} fill="none" stroke="#10B981" strokeWidth="2" />
        {points.map((p, i) => (
          <circle
            key={i}
            cx={p.x}
            cy={p.y}
            r={active === i ? 4 : 2.5}
            fill={p.cumulative_profit >= 0 ? "#10B981" : "#F43F5E"}
            onClick={() => setActive(i)}
          />
        ))}
      </svg>
      <div className="flex gap-0.5">
        {points.map((_, i) => (
          <button
            key={i}
            type="button"
            onClick={() => setActive(i)}
            className="h-6 flex-1"
            aria-label={`データ点${i + 1}`}
          />
        ))}
      </div>
      {activePoint && (
        <div className="mt-2 rounded-lg border border-white/10 bg-surface-light px-3 py-2 text-[11px]">
          <div className="flex justify-between text-slate-400">
            <span>{activePoint.date}</span>
            <span className="truncate pl-2">{activePoint.race_name}</span>
          </div>
          <div className={`num mt-0.5 font-bold ${activePoint.cumulative_profit >= 0 ? "text-emerald" : "text-coral"}`}>
            累計 {formatYen(activePoint.cumulative_profit)}
          </div>
        </div>
      )}
    </div>
  );
}
