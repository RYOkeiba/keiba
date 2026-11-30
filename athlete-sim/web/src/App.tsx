import { useState } from "react";
import { Dashboard } from "./components/Dashboard";
import { FightCamp } from "./components/FightCamp";
import { MatchArena } from "./components/MatchArena";
import { Shop } from "./components/Shop";
import { WeekPlanner } from "./components/WeekPlanner";
import { useGameState } from "./state";
import "./App.css";

type Tab = "home" | "week" | "shop" | "match";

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
        {tab === "match" && (
          <>
            <FightCamp gameState={gameState} onUpdateState={setGameState} />
            <MatchArena gameState={gameState} onUpdateState={setGameState} />
          </>
        )}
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
