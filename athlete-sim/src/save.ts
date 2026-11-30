import { readFileSync, writeFileSync } from "node:fs";
import type { GameState } from "./types.js";

const SAVE_FORMAT_VERSION = 1;

interface SaveFile {
  formatVersion: number;
  savedAtIso: string;
  state: GameState;
}

/** GameState(AthleteState+EconomyState)をJSON文字列にシリアライズする */
export function serializeGameState(state: GameState, now: Date = new Date()): string {
  const save: SaveFile = { formatVersion: SAVE_FORMAT_VERSION, savedAtIso: now.toISOString(), state };
  return JSON.stringify(save, null, 2);
}

/** JSON文字列からGameStateを復元する */
export function deserializeGameState(json: string): GameState {
  const parsed = JSON.parse(json) as SaveFile;
  if (parsed.formatVersion !== SAVE_FORMAT_VERSION) {
    throw new Error(`unsupported save format version: ${parsed.formatVersion}`);
  }
  return parsed.state;
}

export function saveGameStateToFile(state: GameState, filePath: string, now: Date = new Date()): void {
  writeFileSync(filePath, serializeGameState(state, now), "utf-8");
}

export function loadGameStateFromFile(filePath: string): GameState {
  return deserializeGameState(readFileSync(filePath, "utf-8"));
}
