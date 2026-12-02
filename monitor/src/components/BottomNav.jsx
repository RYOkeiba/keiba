const TABS = [
  { key: "timeline", label: "進行", icon: "🗓" },
  { key: "picks", label: "予想", icon: "🎯" },
  { key: "results", label: "戦績", icon: "🏆" },
  { key: "bankroll", label: "収支", icon: "💰" },
  { key: "strategy", label: "戦略", icon: "📊" },
  { key: "evolution", label: "進化", icon: "🧬" },
  { key: "ops", label: "運用", icon: "🛠" },
];

export default function BottomNav({ active, onChange }) {
  return (
    <nav className="safe-bottom fixed inset-x-0 bottom-0 z-30 border-t border-white/10 bg-navy/95 backdrop-blur">
      <div className="mx-auto flex max-w-md">
        {TABS.map((t) => {
          const isActive = active === t.key;
          return (
            <button
              key={t.key}
              type="button"
              onClick={() => onChange(t.key)}
              className="flex flex-1 flex-col items-center justify-center gap-0.5 py-2"
              style={{ minHeight: 56 }}
              aria-current={isActive}
            >
              <span className={`text-[18px] ${isActive ? "scale-110" : "opacity-60"}`}>{t.icon}</span>
              <span className={`text-[10px] font-bold ${isActive ? "text-emerald" : "text-slate-500"}`}>
                {t.label}
              </span>
            </button>
          );
        })}
      </div>
    </nav>
  );
}

export { TABS };
