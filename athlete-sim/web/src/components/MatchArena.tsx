import { useState } from "react";
import {
  applyMatchOutcome,
  applyWaterCut,
  currentNutritionEffects,
  loadSportMaster,
  simulateMatch,
} from "../engine";
import type { GameState, OpponentProfile } from "../engine";

type CutAggressiveness = "none" | "moderate" | "aggressive";

const CUT_LABELS: Record<CutAggressiveness, string> = {
  none: "なし",
  moderate: "中程度",
  aggressive: "急激",
};

const OPPONENT_PRESETS: Record<string, OpponentProfile> = {
  新人: {
    name: "新人選手",
    fitness: { maxStrength: 20, power: 18, hypertrophy: 15, vo2max: 20, anaerobicCapacity: 18, skill: 15 },
    conditionScore: 1.0,
  },
  中堅: {
    name: "中堅選手",
    fitness: { maxStrength: 40, power: 38, hypertrophy: 30, vo2max: 40, anaerobicCapacity: 38, skill: 40 },
    conditionScore: 1.0,
  },
  王者: {
    name: "現役王者",
    fitness: { maxStrength: 65, power: 62, hypertrophy: 45, vo2max: 60, anaerobicCapacity: 60, skill: 68 },
    conditionScore: 1.0,
  },
};

interface MatchArenaProps {
  gameState: GameState;
  onUpdateState: (next: GameState) => void;
}

export function MatchArena({ gameState, onUpdateState }: MatchArenaProps) {
  const sportMaster = loadSportMaster();
  const [sportId, setSportId] = useState(sportMaster.sports[0].id);
  const [opponentKey, setOpponentKey] = useState<keyof typeof OPPONENT_PRESETS>("中堅");
  const [cut, setCut] = useState<CutAggressiveness>("none");
  const [reHydrationHours, setReHydrationHours] = useState(20);
  const [resultLog, setResultLog] = useState<string[] | null>(null);
  const [won, setWon] = useState<boolean | null>(null);

  const sport = sportMaster.sports.find((s) => s.id === sportId)!;

  function fight() {
    const opponent = OPPONENT_PRESETS[opponentKey];
    const weightCut =
      sport.hasWeightClass && cut !== "none"
        ? applyWaterCut(gameState.athlete.bodyWeightKg, cut)
        : undefined;
    const nutrition = currentNutritionEffects(gameState.economy);

    const outcome = simulateMatch(gameState.athlete, {
      day: gameState.athlete.day,
      sport,
      opponent,
      weightCut: weightCut ? { hydrationPctAtWeighIn: weightCut.hydrationPctAtWeighIn, reHydrationHours } : undefined,
      weightCutSideEffectReduction: nutrition.weightCutSideEffectReduction,
    });

    const nextEconomy = applyMatchOutcome(gameState.economy, gameState.athlete.day, sport.id, opponent.name, outcome);
    onUpdateState({ ...gameState, economy: nextEconomy });
    setResultLog(outcome.log);
    setWon(outcome.won);
  }

  return (
    <div className="panel">
      <h3 className="section-title">試合に出る</h3>
      <label className="field">
        競技
        <select value={sportId} onChange={(e) => setSportId(e.target.value)}>
          {sportMaster.sports.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
              {s.hasWeightClass ? "(階級制)" : ""}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        対戦相手
        <select value={opponentKey} onChange={(e) => setOpponentKey(e.target.value as keyof typeof OPPONENT_PRESETS)}>
          {Object.keys(OPPONENT_PRESETS).map((key) => (
            <option key={key} value={key}>
              {key}
            </option>
          ))}
        </select>
      </label>

      {sport.hasWeightClass && (
        <>
          <label className="field">
            減量(水抜き)
            <div className="segmented">
              {(["none", "moderate", "aggressive"] as CutAggressiveness[]).map((c) => (
                <button
                  key={c}
                  type="button"
                  className={cut === c ? "segmented__active" : ""}
                  onClick={() => setCut(c)}
                >
                  {CUT_LABELS[c]}
                </button>
              ))}
            </div>
          </label>
          <label className="field">
            計量〜試合までのリハイドレーション時間(h)
            <input
              type="number"
              min={0}
              max={48}
              value={reHydrationHours}
              onChange={(e) => setReHydrationHours(Number(e.target.value))}
            />
          </label>
        </>
      )}

      <button type="button" className="primary-btn" onClick={fight}>
        試合開始
      </button>

      {resultLog && (
        <div className={`match-result ${won ? "match-result--win" : "match-result--lose"}`}>
          <div className="match-result__banner">{won ? "勝利！" : "敗北…"}</div>
          <pre className="match-result__log">{resultLog.join("\n")}</pre>
        </div>
      )}
    </div>
  );
}
