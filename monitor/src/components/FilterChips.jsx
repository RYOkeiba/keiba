export default function FilterChips({ options, active, onChange }) {
  return (
    <div className="scrollbar-none flex gap-1.5 overflow-x-auto px-4 py-2">
      {options.map((opt) => {
        const isActive = active === opt.key;
        return (
          <button
            key={opt.key}
            type="button"
            onClick={() => onChange(opt.key)}
            className={`shrink-0 whitespace-nowrap rounded-full border px-3 py-1.5 text-[12px] font-semibold ${
              isActive
                ? "border-emerald bg-emerald/15 text-emerald"
                : "border-white/10 bg-surface text-slate-400"
            }`}
            style={{ minHeight: 32 }}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
