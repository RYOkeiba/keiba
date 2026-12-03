import { useEffect, useState } from "react";
import { useDashboardData } from "./lib/useDashboardData";
import { formatYen, formatPct } from "./lib/format";
import Timeline from "./views/Timeline";
import Picks from "./views/Picks";
import Results from "./views/Results";
import Bankroll from "./views/Bankroll";
import Evolution from "./views/Evolution";
import Ops from "./views/Ops";
import Strategy from "./views/Strategy";

const VIEWS = [
  { key: "timeline", label: "進行" },
  { key: "picks", label: "予想" },
  { key: "results", label: "戦績" },
  { key: "bankroll", label: "収支" },
  { key: "evolution", label: "進化" },
  { key: "ops", label: "運用" },
  { key: "strategy", label: "戦略" },
];

const fetchClock = new Intl.DateTimeFormat("ja-JP", {
  timeZone: "Asia/Tokyo", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

export default function App() {
  const { data, error } = useDashboardData();
  const [view, setView] = useState("timeline");
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 30000);
    return () => clearInterval(t);
  }, []);

  if (error) {
    return <main className="p-4 text-[13px] text-red-400">データを読み込めませんでした: {error}</main>;
  }
  if (!data) {
    return <main className="p-4 text-[13px] text-slate-400">読み込み中…</main>;
  }
  const hud = data.hud ?? {};
  const hasLocalSettlement = (data.streams?.LOCAL?.n_races ?? 0) > 0;
  const fetchedTime = Date.parse(data.fetched_at);
  const fetchedLabel = Number.isFinite(fetchedTime) ? fetchClock.format(fetchedTime) + " JST" : "未確認";
  return (
    <div className="mx-auto min-h-full max-w-lg pb-20">
      <header className="sticky top-0 z-40 border-b border-white/10 bg-navy/95 px-4 py-2.5 backdrop-blur">
        <h1 className="text-[15px] font-bold">競馬AI運用モニター</h1>
        <div className="num flex flex-wrap gap-x-3 text-[11px] text-slate-400">
          <span>中央生成 {data.generated_at ? String(data.generated_at).slice(0, 16).replace("T", " ") : "未確認"}</span>
          <span>取得 {fetchedLabel}</span>
        </div>
        <div className="num mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[12px] text-slate-300">
          <span>合計損益（検証済み分） <b className={hud.total_profit >= 0 ? "text-emerald" : "text-red-400"}>{formatYen(hud.total_profit)}</b></span>
          <span>中央 {formatYen(hud.jra_profit)}／地方 {hasLocalSettlement ? formatYen(hud.local_profit) : "精算確認なし"}</span>
          <span>回収率 中央 <b>{formatPct(hud.jra_roi_pct)}</b>／地方 <b>{hasLocalSettlement ? formatPct(hud.local_roi_pct) : "—"}</b></span>
          {hud.next_race && <span className="truncate">次: {hud.next_race.race_name}</span>}
        </div>
        {data.quarantine?.count > 0 && (
          <p className="mt-1 text-[11px] text-gold">隔離データ {data.quarantine.count}件（集計に含めていません）</p>
        )}
      </header>
      <main className="px-3 py-3">
        {view === "timeline" && <Timeline data={data} now={now} />}
        {view === "picks" && <Picks data={data} />}
        {view === "results" && <Results data={data} />}
        {view === "bankroll" && <Bankroll data={data} />}
        {view === "evolution" && <Evolution data={data} />}
        {view === "ops" && <Ops data={data} />}
        {view === "strategy" && <Strategy data={data} />}
      </main>
      <nav className="safe-bottom fixed inset-x-0 bottom-0 z-40 border-t border-white/10 bg-navy/95 backdrop-blur">
        <div className="mx-auto flex max-w-lg">
          {VIEWS.map((v) => (
            <button
              key={v.key}
              type="button"
              onClick={() => setView(v.key)}
              className={`flex-1 py-2.5 text-[12px] font-bold ${view === v.key ? "text-gold" : "text-slate-400"}`}
            >
              {v.label}
            </button>
          ))}
        </div>
      </nav>
    </div>
  );
}
