import { useEffect, useState } from "react";
import { formatYen } from "../lib/format";

export const panels = "rounded-xl border border-white/10 bg-surface p-4";
export const money = (v) => Number.isFinite(v) ? formatYen(v) : "—";
export const pct = (v) => Number.isFinite(v) ? v.toFixed(1) + "%" : "—";
export const count = (v) => Number.isInteger(v) ? v.toLocaleString("ja-JP") : "—";
export function View({ title, intro, children }) {
  return <section className="space-y-3 px-4 py-4" aria-label={title}>
    <header><h1 className="text-lg font-bold text-gold">{title}</h1><p className="text-xs text-slate-400">{intro}</p></header>
    {children}
  </section>;
}
export function Rows({ values }) {
  return <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-2 text-sm">
    {values.map(([label, value]) => <div key={label} className="contents"><dt className="text-slate-400">{label}</dt><dd className="text-right tabular-nums">{value ?? "—"}</dd></div>)}
  </dl>;
}
export function useViewFile(name) {
  const [state, setState] = useState({ status: "loading", value: null });
  useEffect(() => {
    const controller = new AbortController();
    fetch(import.meta.env.BASE_URL + name, { cache: "no-store", signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then((value) => setState({ status: "ready", value }))
      .catch((err) => { if (err.name !== "AbortError") setState({ status: "unavailable", value: null }); });
    return () => controller.abort();
  }, [name]);
  return state;
}
export function FileStatus({ status }) {
  return <p role="status" className="text-sm text-slate-400">{status === "loading" ? "読み込み中…" : "データを確認できません"}</p>;
}
