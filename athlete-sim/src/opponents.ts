import type { OpponentProfile } from "./types.js";

/**
 * 試合シミュレーターの対戦相手プリセット(PDCA#3で導入、PDCA#5でfightCamp.tsからも
 * 再利用するためengine側に移動)。新人/中堅/王者の3段階固定。
 */
export const OPPONENT_PRESETS: Record<string, OpponentProfile> = {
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
