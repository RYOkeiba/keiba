import { FITNESS_AXES, computeForm } from "./adaptation.js";
import { FITNESS_TAU } from "./constants.js";
import { getExercise } from "./data.js";
import {
  createInitialEconomy,
  currentGymRank,
  currentGymStimulusMultiplier,
  currentNutritionEffects,
  currentSleepQualityCap,
  filterSessionsByGymRank,
  workJob,
} from "./economy.js";
import { createInitialAthlete } from "./adaptation.js";
import { stepDay } from "./simulate.js";
import type {
  AthleteState,
  DaySummary,
  EconomyState,
  FitnessAxis,
  FitnessState,
  GameState,
  JobOutcome,
  SessionItem,
} from "./types.js";

export interface GameDayInput {
  sessions: SessionItem[];
  sleepQuality: number;
  carbIntakeGrams: number;
  calorieBalanceKcal?: number;
  supplementIds?: string[];
  /** 当日働くバイトID(任意) */
  jobId?: string;
}

export interface StepGameDayResult {
  state: GameState;
  summary: DaySummary;
  blockedSessions: SessionItem[];
  jobOutcome?: JobOutcome;
}

export function createInitialGameState(bodyWeightKg: number, startingMoneyYen = 50000): GameState {
  return {
    athlete: createInitialAthlete(bodyWeightKg),
    economy: createInitialEconomy(startingMoneyYen),
  };
}

/**
 * PDCA#1の `stepDay` (フィットネス-疲労エンジン本体)は変更せず、その前後に
 * 経済(ジム設備ランク・睡眠品質の上限/下限・栄養効率・バイトのトレードオフ)の効果を
 * 合成するラッパー。
 *
 * フィットネスへのジム/栄養ボーナスは、decay(既知の指数減衰)と刺激(今日のインパルス)を
 * 分解してインパルス側だけに倍率を掛ける(= stepDayの出力から逆算する)ことで、
 * PDCA#1のロジック自体には一切手を加えずに正確に合成している。
 *
 * 前日の夜勤バイトによる睡眠品質ペナルティは `state.economy.pendingSleepQualityPenalty`
 * (GameStateの一部、セーブ/ロード対象)に保持されており、呼び出し側が手動で引き継ぐ必要はない。
 */
export function stepGameDay(state: GameState, input: GameDayInput): StepGameDayResult {
  const gymRank = currentGymRank(state.economy);
  const gymStimulusMultiplier = currentGymStimulusMultiplier(state.economy);
  const nutrition = currentNutritionEffects(state.economy);
  const sleepCap = currentSleepQualityCap(state.economy);

  const incomingSleepPenalty = state.economy.pendingSleepQualityPenalty;
  const { allowed, blocked } = filterSessionsByGymRank(input.sessions, gymRank, getExercise);

  const effectiveSleepQuality = Math.min(sleepCap, Math.max(0, input.sleepQuality - incomingSleepPenalty));
  const effectiveCarbIntake = input.carbIntakeGrams * nutrition.glycogenRefillEfficiency;

  let economy: EconomyState = state.economy;
  let jobOutcome: JobOutcome | undefined;
  if (input.jobId) {
    const worked = workJob(economy, input.jobId, state.athlete.day + 1);
    economy = worked.economy;
    jobOutcome = worked.outcome;
  }
  // 翌日に引き継ぐ睡眠ペナルティを更新する(今日バイトをしなければ0にリセットされ、累積しない)
  economy = { ...economy, pendingSleepQualityPenalty: jobOutcome?.sleepQualityPenaltyNextDay ?? 0 };

  const { athlete: rawNextAthlete } = stepDay(state.athlete, {
    sessions: allowed,
    sleepQuality: effectiveSleepQuality,
    carbIntakeGrams: effectiveCarbIntake,
    calorieBalanceKcal: input.calorieBalanceKcal,
    supplementIds: input.supplementIds,
  });

  const adjustedFitness = rescaleFitnessImpulse(state.athlete, rawNextAthlete.fitness, (axis) => {
    let multiplier = gymStimulusMultiplier;
    if (axis === "hypertrophy") multiplier *= nutrition.proteinSynthesisMultiplier;
    return multiplier;
  });

  const adjustedFatigue = { ...rawNextAthlete.fatigue };
  if (jobOutcome) {
    adjustedFatigue.muscleDamage += jobOutcome.fatigueImpulse.muscleDamage;
    adjustedFatigue.jointStress += jobOutcome.fatigueImpulse.jointStress;
  }

  const nextAthlete: AthleteState = { ...rawNextAthlete, fitness: adjustedFitness, fatigue: adjustedFatigue };

  const summary: DaySummary = {
    day: nextAthlete.day,
    form: computeForm(nextAthlete),
    fitness: nextAthlete.fitness,
    fatigue: nextAthlete.fatigue,
    glycogen: nextAthlete.glycogen,
    bodyWeightKg: nextAthlete.bodyWeightKg,
    hydrationPct: nextAthlete.hydrationPct,
    injuryTriggeredToday: nextAthlete.injuryEvents.length > state.athlete.injuryEvents.length,
    maxInjuryRiskToday: 0,
  };

  return {
    state: { athlete: nextAthlete, economy },
    summary,
    blockedSessions: blocked,
    jobOutcome,
  };
}

/**
 * stepDayが返した「今日の統合結果」から、今日加算されたインパルス分だけを
 * decay(既知の指数減衰, PDCA#1と同じ式)から逆算して取り出し、axisMultiplierで
 * 指定した倍率をインパルス側にだけ掛け直す。
 */
function rescaleFitnessImpulse(
  prevAthlete: AthleteState,
  rawNextFitness: FitnessState,
  axisMultiplier: (axis: FitnessAxis) => number,
): FitnessState {
  const result = { ...rawNextFitness };
  for (const axis of FITNESS_AXES) {
    const decayedPrev = prevAthlete.fitness[axis] * Math.exp(-1 / FITNESS_TAU[axis]);
    const impulseToday = rawNextFitness[axis] - decayedPrev;
    const multiplier = axisMultiplier(axis);
    result[axis] = Math.max(0, decayedPrev + impulseToday * multiplier);
  }
  return result;
}
