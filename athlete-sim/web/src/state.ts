import { useCallback, useEffect, useState } from "react";
import { createInitialGameState, deserializeGameState, serializeGameState } from "./engine";
import type { GameState } from "./engine";

const STORAGE_KEY = "athlete-sim:gamestate:v1";
const STARTING_BODY_WEIGHT_KG = 70;
const STARTING_MONEY_YEN = 50000;

function loadFromStorage(): GameState {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return createInitialGameState(STARTING_BODY_WEIGHT_KG, STARTING_MONEY_YEN);
    return deserializeGameState(raw);
  } catch {
    return createInitialGameState(STARTING_BODY_WEIGHT_KG, STARTING_MONEY_YEN);
  }
}

/** GameStateをReact stateとして保持し、変更ごとにlocalStorageへ自動保存する */
export function useGameState() {
  const [gameState, setGameState] = useState<GameState>(() => loadFromStorage());
  const [lastSavedAt, setLastSavedAt] = useState<Date | null>(null);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, serializeGameState(gameState));
    setLastSavedAt(new Date());
  }, [gameState]);

  const resetGame = useCallback(() => {
    localStorage.removeItem(STORAGE_KEY);
    setGameState(createInitialGameState(STARTING_BODY_WEIGHT_KG, STARTING_MONEY_YEN));
  }, []);

  return { gameState, setGameState, resetGame, lastSavedAt };
}
