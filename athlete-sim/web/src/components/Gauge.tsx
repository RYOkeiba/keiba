interface GaugeProps {
  label: string;
  value: number;
  max: number;
  tone?: "fitness" | "fatigue" | "neutral";
  valueLabel?: string;
}

export function Gauge({ label, value, max, tone = "neutral", valueLabel }: GaugeProps) {
  const pct = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0;
  return (
    <div className={`gauge gauge--${tone}`}>
      <div className="gauge__row">
        <span className="gauge__label">{label}</span>
        <span className="gauge__value">{valueLabel ?? value.toFixed(1)}</span>
      </div>
      <div className="gauge__track">
        <div className="gauge__fill" style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}
