import {
  CNS_OUTPUT_DEHYDRATION_COEF,
  DURABILITY_DEHYDRATION_COEF,
  REHYDRATION_RATE_PER_HOUR,
  STAMINA_DEHYDRATION_COEF,
} from "./constants.js";
import type { CutAggressiveness } from "./types.js";

// PDCA#5: types.tsに移動(FightEntry.cutPlannedでも使うため)。既存の呼び出し元との互換のため
// このファイルからも参照できるよう re-export する。
export type { CutAggressiveness };

/** 強度ごとの体重に対する急速水抜き量(%) */
const CUT_WATER_LOSS_PCT_OF_BODYWEIGHT: Record<CutAggressiveness, number> = {
  none: 0,
  moderate: 3,
  aggressive: 7,
};

/** 体重%の急速な水分減少が、体内の水分状態(hydrationPct)に与える影響の倍率 */
const HYDRATION_IMPACT_PER_BODYWEIGHT_PCT = 8;

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

export interface WeighInResult {
  weighInWeightKg: number;
  hydrationPctAtWeighIn: number;
  waterLossKg: number;
}

/** 計量直前に行う急速水抜きを適用し、計量時の体重と水分状態を返す */
export function applyWaterCut(bodyWeightKg: number, aggressiveness: CutAggressiveness): WeighInResult {
  const lossPct = CUT_WATER_LOSS_PCT_OF_BODYWEIGHT[aggressiveness];
  const waterLossKg = bodyWeightKg * (lossPct / 100);
  const hydrationPctAtWeighIn = clamp(100 - lossPct * HYDRATION_IMPACT_PER_BODYWEIGHT_PCT, 0, 100);
  return {
    weighInWeightKg: bodyWeightKg - waterLossKg,
    hydrationPctAtWeighIn,
    waterLossKg,
  };
}

export interface CompetitionPerformance {
  /** 0-1、1.0が完全体 */
  stamina: number;
  strikeDurability: number;
  cnsOutput: number;
  compositeScore: number;
  hydrationPctAtStart: number;
}

/**
 * 計量後、試合開始までのリハイドレーション時間(hour)を経て、試合当日のパフォーマンスを算出する。
 * 急激な水抜きほど、短いリハイドレーション時間では水分状態が戻りきらず、
 * スタミナ・打撃(物理)耐性・CNS出力が複合的に低下する。
 */
export function competitionDayPerformance(
  hydrationPctAtWeighIn: number,
  reHydrationHours: number,
): CompetitionPerformance {
  const recoveredHydration = clamp(
    hydrationPctAtWeighIn + reHydrationHours * REHYDRATION_RATE_PER_HOUR,
    0,
    100,
  );
  const deficitFraction = (100 - recoveredHydration) / 100;

  const stamina = clamp(1 - STAMINA_DEHYDRATION_COEF * deficitFraction, 0, 1);
  const strikeDurability = clamp(1 - DURABILITY_DEHYDRATION_COEF * deficitFraction, 0, 1);
  const cnsOutput = clamp(1 - CNS_OUTPUT_DEHYDRATION_COEF * deficitFraction, 0, 1);
  const compositeScore = (stamina + strikeDurability + cnsOutput) / 3;

  return { stamina, strikeDurability, cnsOutput, compositeScore, hydrationPctAtStart: recoveredHydration };
}
