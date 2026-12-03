import { useEffect, useState } from "react";
import { useDashboardData } from "./lib/useDashboardData";
import Hud from "./components/Hud";
import CompanionBubble from "./components/CompanionBubble";
import BottomNav from "./components/BottomNav";
import RaceDetailSheet from "./components/RaceDetailSheet";
import TimelineTab from "./tabs/TimelineTab";
import PicksTab from "./tabs/PicksTab";
import ResultsTab from "./tabs/ResultsTab";
import BankrollTab from "./tabs/BankrollTab";
import StreamTotals from "./components/StreamTotals";
import EvolutionTab from "./tabs/EvolutionTab";
import StrategyTab from "./tabs/StrategyTab";
import OpsTab from "./tabs/OpsTab";

export default function App() {
  const { data, error } = useDashboardData();
  const [tab, setTab] = useState("timeline");
  const [openRace, setOpenRace] = useState(null);
  const [now, setNow] = useState(new Date());

  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 30000);
    return () => clearInterval(id);
  }, []);

  if (error) {
    return (
      <div className="flex min-h-screen items-center justify-center p-6 text-center text-coral">
        dashboard_data.json の読み込みに失敗しました: {error}
      </div>
    );
  }
  if (!data) {
    return <div className="flex min-h-screen items-center justify-center text-slate-500">読み込み中...</div>;
  }

  const allRaces = data.timeline.races;

  return (
    <div className="mx-auto min-h-screen max-w-md pb-24">
      <Hud hud={data.hud} />
      <CompanionBubble agentStatus={data.agent_status} />

      {tab === "timeline" && (
        <TimelineTab races={allRaces} pipelineHealth={data.timeline.pipeline_health} onOpenRace={setOpenRace} now={now} />
      )}
      {tab === "picks" && <PicksTab races={data.picks} onOpenRace={setOpenRace} now={now} />}
      {tab === "results" && <ResultsTab races={data.results} onOpenRace={setOpenRace} now={now} />}
      {tab === "bankroll" && <StreamTotals streams={data.streams} localScheduled={allRaces.some((r) => r.stream_id === "LOCAL")} />}
      {tab === "bankroll" && <BankrollTab bankroll={data.bankroll} races={data.results.filter((r) => (r.stream_id ?? "JRA") === "JRA")} />}
      {tab === "strategy" && <StrategyTab />}
      {tab === "ops" && <OpsTab />}
      {tab === "evolution" && <EvolutionTab evolution={data.evolution} alphaFactory={data.alpha_factory} />}

      <BottomNav active={tab} onChange={setTab} />
      <RaceDetailSheet race={openRace} onClose={() => setOpenRace(null)} />

      <p className="px-4 pb-4 pt-2 text-center text-[10px] text-slate-600">
        最終更新: {new Date(data.generated_at).toLocaleString("ja-JP")}
      </p>
    </div>
  );
}
