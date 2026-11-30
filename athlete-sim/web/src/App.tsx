import { useState } from "react";
import { Dashboard } from "./components/Dashboard";
import { FightCamp } from "./components/FightCamp";
import { MatchArena } from "./components/MatchArena";
import { Shop } from "./components/Shop";
import { WeekPlanner } from "./components/WeekPlanner";
import { useGameState } from "./state";
import "./App.css";

type Tab = "home" | "week" | "shop" | "match";
type MatchMode = "entry" | "exhibition";

const TABS: { key: Tab; label: string }[] = [
  { key: "home", label: "ホーム" },
  { key: "week", label: "週間編成" },
  { key: "shop", label: "ショップ" },
  { key: "match", label: "試合" },
];

function App() {
  const { gameState, setGameState, resetGame, lastSavedAt } = useGameState();
  const [tab, setTab] = useState<Tab>("home");
  const [weekLog, setWeekLog] = useState<string[]>([]);
  const [matchMode, setMatchMode] = useState<MatchMode>("entry");
  const hasActiveFightEntry = Boolean(gameState.economy.upcomingFightEntry);

  function handleApplyWeek(nextState: typeof gameState, log: string[]) {
    setGameState(nextState);
    setWeekLog(log);
    setTab("home");
  }

  function handleResetGame() {
    if (window.confirm("この端末に保存されたデータを削除して最初からやり直します。よろしいですか？")) {
      resetGame();
      setWeekLog([]);
    }
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <h1>athlete-sim</h1>
        <p className="app-header__subtitle">アスリート育成シミュレーション</p>
      </header>

      <nav className="tab-bar" aria-label="画面切り替え">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            className={tab === t.key ? "tab-bar__active" : ""}
            onClick={() => setTab(t.key)}
          >
            {t.label}
          </button>
        ))}
      </nav>

      <main className="app-main">
        {tab === "home" && (
          <>
            {weekLog.length > 0 && (
              <div className="panel">
                <h3 className="section-title">直近の週の結果</h3>
                <ul className="plain-list">
                  {weekLog.map((line, i) => (
                    <li key={i}>{line}</li>
                  ))}
                </ul>
              </div>
            )}
            <Dashboard gameState={gameState} />
          </>
        )}
        {tab === "week" && <WeekPlanner gameState={gameState} onApplyWeek={handleApplyWeek} />}
        {tab === "shop" && <Shop gameState={gameState} onUpdateState={setGameState} />}
        {tab === "match" &&
          (hasActiveFightEntry ? (
            <FightCamp gameState={gameState} onUpdateState={setGameState} />
          ) : (
            <>
              <div className="segmented match-mode-toggle">
                <button
                  type="button"
                  className={matchMode === "entry" ? "segmented__active" : ""}
                  onClick={() => setMatchMode("entry")}
                >
                  本戦にエントリー
                </button>
                <button
                  type="button"
                  className={matchMode === "exhibition" ? "segmented__active" : ""}
                  onClick={() => setMatchMode("exhibition")}
                >
                  エキシビション(今すぐ)
                </button>
              </div>
              <p className="muted small match-mode-hint">
                {matchMode === "entry"
                  ? "階級制の試合を2〜6週間後に予約し、減量計画を経て計量→試合まで自動で進みます。"
                  : "階級に関係なく今すぐ1試合だけ行います(結果はすぐ反映されますが本戦の記録とは別枠です)。"}
              </p>
              {matchMode === "entry" ? (
                <FightCamp gameState={gameState} onUpdateState={setGameState} />
              ) : (
                <MatchArena gameState={gameState} onUpdateState={setGameState} />
              )}
            </>
          ))}
      </main>

      <footer className="app-footer">
        <span>{lastSavedAt ? `自動保存済み: ${lastSavedAt.toLocaleTimeString()}` : "未保存"}</span>
        <button type="button" className="link-btn" onClick={handleResetGame}>
          データを削除してやり直す
        </button>
      </footer>
    </div>
  );
}

export default App;
