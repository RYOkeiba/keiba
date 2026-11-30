import type { AthleteState, FatigueAxis, FatigueState, FitnessAxis, FitnessState } from "./types.js";
import {
  AEROBIC_LOAD_EMA_DECAY,
  FATIGUE_TAU,
  FITNESS_TAU,
  INTERFERENCE_COEF,
  SLEEP_CNS_RECOVERY_COEF,
  SLEEP_HYPERTROPHY_GAIN_BASE,
  SLEEP_HYPERTROPHY_GAIN_SLOPE,
  SLEEP_MUSCLE_RECOVERY_COEF,
} from "./constants.js";

// PDCA#2(gameState.ts)がジム/栄養アップグレードによる刺激量の再スケールに再利用するため export する
// (値・ロジックは変更していない、既存の内部定数を公開しているだけ)
export const FITNESS_AXES: FitnessAxis[] = [
  "maxStrength",
  "power",
  "hypertrophy",
  "vo2max",
  "anaerobicCapacity",
  "skill",
];
export const FATIGUE_AXES: FatigueAxis[] = ["cnsFatigue", "muscleDamage", "jointStress"];

export function zeroFitness(): FitnessState {
  return { maxStrength: 0, power: 0, hypertrophy: 0, vo2max: 0, anaerobicCapacity: 0, skill: 0 };
}

export function zeroFatigue(): FatigueState {
  return { cnsFatigue: 0, muscleDamage: 0, jointStress: 0 };
}

/**
 * 干渉効果(Concurrent Training Effect): 直近の有酸素負荷が高いほど、
 * 最大筋力・筋肥大の適応効率(ゲイン係数)を下げる。
 */
export function interferenceMultiplier(aerobicLoadEma: number): number {
  return 1 / (1 + INTERFERENCE_COEF * aerobicLoadEma);
}

/** 睡眠品質がGH分泌・CNS/筋修復速度に与える、筋肥大ゲインへの補正 */
export function sleepHypertrophyGainMultiplier(sleepQuality: number): number {
  return SLEEP_HYPERTROPHY_GAIN_BASE + SLEEP_HYPERTROPHY_GAIN_SLOPE * sleepQuality;
}

/**
 * 1日分のフィットネス/疲労の指数減衰＋刺激加算(Impulse-Response/Banisterモデル)を適用する。
 * 疲労の時定数(FATIGUE_TAU)はフィットネスの時定数(FITNESS_TAU)より短く設定されており、
 * 適切な休養・ディロードを挟むとフィットネスを保ったまま疲労だけが先に抜け、
 * Form(= フィットネス − 疲労)がピークを作る(ピーキング/超回復)挙動になる。
 */
export function integrateDay(
  athlete: AthleteState,
  fitnessImpulse: Partial<FitnessState>,
  fatigueImpulse: Partial<FatigueState>,
  aerobicLoadUnitsToday: number,
  sleepQuality: number,
): AthleteState {
  const interference = interferenceMultiplier(athlete.aerobicLoadEma);
  const hypertrophySleepGain = sleepHypertrophyGainMultiplier(sleepQuality);

  const nextFitness = { ...athlete.fitness };
  for (const axis of FITNESS_AXES) {
    const decayed = athlete.fitness[axis] * Math.exp(-1 / FITNESS_TAU[axis]);
    let impulse = fitnessImpulse[axis] ?? 0;
    if (axis === "maxStrength" || axis === "hypertrophy") impulse *= interference;
    if (axis === "hypertrophy") impulse *= hypertrophySleepGain;
    nextFitness[axis] = Math.max(0, decayed + impulse);
  }

  const nextFatigue = { ...athlete.fatigue };
  for (const axis of FATIGUE_AXES) {
    const decayed = athlete.fatigue[axis] * Math.exp(-1 / FATIGUE_TAU[axis]);
    const impulse = fatigueImpulse[axis] ?? 0;
    // 睡眠品質が高いほど、指数減衰に加えて追加の回復(CNS・GH由来の筋修復)が乗る
    const sleepBonus =
      axis === "cnsFatigue"
        ? SLEEP_CNS_RECOVERY_COEF * sleepQuality * decayed
        : axis === "muscleDamage"
          ? SLEEP_MUSCLE_RECOVERY_COEF * sleepQuality * decayed
          : 0;
    nextFatigue[axis] = Math.max(0, decayed - sleepBonus + impulse);
  }

  const nextAerobicLoadEma = athlete.aerobicLoadEma * AEROBIC_LOAD_EMA_DECAY + aerobicLoadUnitsToday;

  return {
    ...athlete,
    fitness: nextFitness,
    fatigue: nextFatigue,
    aerobicLoadEma: nextAerobicLoadEma,
  };
}

/** Form = フィットネス総合 − 疲労総合。ピーキング(超回復)の判定に使う */
export function computeForm(athlete: AthleteState): number {
  const fitnessTotal = FITNESS_AXES.reduce((sum, axis) => sum + athlete.fitness[axis], 0);
  const fatigueTotal = FATIGUE_AXES.reduce((sum, axis) => sum + athlete.fatigue[axis], 0);
  return fitnessTotal - fatigueTotal;
}

export function createInitialAthlete(bodyWeightKg: number): AthleteState {
  return {
    day: 0,
    fitness: zeroFitness(),
    fatigue: zeroFatigue(),
    glycogen: 100,
    bodyWeightKg,
    hydrationPct: 100,
    aerobicLoadEma: 0,
    injuryEvents: [],
  };
}
