import type {
  AthleteState,
  Exercise,
  FatigueAxis,
  FitnessAxis,
  SessionItem,
  StimulusResult,
  Supplement,
} from "./types.js";
import {
  CNS_SCALE,
  GLYCOGEN_INJURY_RISK_BONUS,
  GLYCOGEN_LOW_THRESHOLD,
  GLYCOGEN_PERFORMANCE_PENALTY_COEF,
  INJURY_CNS_WEIGHT,
  INJURY_JOINT_WEIGHT,
  INTENSITY_FACTOR,
  JOINT_STRESS_SCALE,
  MUSCLE_DAMAGE_SCALE,
  STIMULUS_SCALE,
} from "./constants.js";

/** 強度モード(堅実/標準/限界突破)ごとの怪我リスク直接倍率。限界突破(RIR0以下/強制レップ)は非線形に跳ねる */
const MODE_INJURY_RISK_MULTIPLIER: Record<string, number> = {
  conservative: 0.55,
  standard: 1.0,
  overreach: 1.9,
};

function activeEffect(supplements: Supplement[], pick: (s: Supplement) => number | undefined): number {
  // 同種効果は乗算で合成（複数サプリ想定時も破綻しないよう安全側に倍率そのまま掛ける）
  let multiplier = 1;
  for (const s of supplements) {
    const v = pick(s);
    if (typeof v === "number") multiplier *= v;
  }
  return multiplier;
}

function sumEffect(supplements: Supplement[], pick: (s: Supplement) => number | undefined): number {
  let sum = 0;
  for (const s of supplements) {
    const v = pick(s);
    if (typeof v === "number") sum += v;
  }
  return sum;
}

/**
 * 種目×強度モード×当日の疲労/グリコーゲン状態 から、
 * 当日の刺激量(フィットネスへの加算候補)・疲労加算・怪我リスクを計算する。
 * RIRは手入力せず、強度モードから内部的に実効RIR相当(intensityFactor)を推定する。
 */
export function computeStimulus(
  exercise: Exercise,
  session: SessionItem,
  athlete: AthleteState,
  activeSupplements: Supplement[],
): StimulusResult {
  const baseIntensity = INTENSITY_FACTOR[session.mode];
  const isTimeBased = exercise.type === "aerobic" || exercise.type === "skill";
  const volumeUnits = isTimeBased ? session.minutes ?? 20 : session.sets ?? 3;

  // グリコーゲン枯渇時のパフォーマンス低下(高重量トレの出力低下)
  const glycogenDeficitFraction = Math.max(
    0,
    (GLYCOGEN_LOW_THRESHOLD - athlete.glycogen) / GLYCOGEN_LOW_THRESHOLD,
  );
  const performanceFactor = 1 - GLYCOGEN_PERFORMANCE_PENALTY_COEF * glycogenDeficitFraction;

  const creatineBoost = activeEffect(activeSupplements, (s) => s.effects.highIntensityOutputMultiplier);
  const caffeineBoost = activeEffect(activeSupplements, (s) => s.effects.cnsOutputMultiplier);
  const wheyBoost = activeEffect(activeSupplements, (s) => s.effects.proteinSynthesisMultiplier);
  const betaAlanineBuffer = activeEffect(activeSupplements, (s) => s.effects.anaerobicBufferMultiplier);

  const effectiveIntensity = baseIntensity * performanceFactor;
  const stimulusMagnitude = volumeUnits * effectiveIntensity * STIMULUS_SCALE;

  const fitnessImpulse: Partial<Record<FitnessAxis, number>> = {};
  for (const [axis, weight] of Object.entries(exercise.fitnessWeights) as [FitnessAxis, number][]) {
    if (!weight) continue;
    let value = stimulusMagnitude * weight;
    if (axis === "hypertrophy") value *= wheyBoost;
    if (axis === "maxStrength" || axis === "power" || axis === "anaerobicCapacity") {
      value *= creatineBoost;
    }
    if (axis === "power" || axis === "maxStrength" || axis === "anaerobicCapacity") {
      value *= caffeineBoost;
    }
    fitnessImpulse[axis] = value;
  }

  // ベータアラニン(乳酸緩衝)は無酸素性の高い種目の疲労コストをわずかに下げる
  const isAnaerobicHeavy = (exercise.fitnessWeights.anaerobicCapacity ?? 0) > 0.1;
  const fatigueDamper = isAnaerobicHeavy ? 1 / betaAlanineBuffer : 1;

  // カフェインはCNS出力を上げる代わりにCNS疲労コストもわずかに上乗せする(トレードオフ)
  const cnsLoadMultiplier = caffeineBoost > 1 ? 1 + (caffeineBoost - 1) * 0.6 : 1;

  const cnsFatigueImpulse =
    exercise.cnsLoad * volumeUnits * baseIntensity * CNS_SCALE * cnsLoadMultiplier * fatigueDamper;
  const muscleDamageImpulse =
    exercise.muscleDamage * volumeUnits * baseIntensity * MUSCLE_DAMAGE_SCALE * fatigueDamper;
  const jointStressImpulse = exercise.jointStress * volumeUnits * baseIntensity * JOINT_STRESS_SCALE;

  const fatigueImpulse: Partial<Record<FatigueAxis, number>> = {
    cnsFatigue: cnsFatigueImpulse,
    muscleDamage: muscleDamageImpulse,
    jointStress: jointStressImpulse,
  };

  const postCns = athlete.fatigue.cnsFatigue + cnsFatigueImpulse;
  const postJoint = athlete.fatigue.jointStress + jointStressImpulse;
  const modeRiskMultiplier = MODE_INJURY_RISK_MULTIPLIER[session.mode];
  const glycogenInjuryBonus = glycogenDeficitFraction * GLYCOGEN_INJURY_RISK_BONUS;

  const injuryRiskScore =
    (INJURY_CNS_WEIGHT * (postCns / 100) + INJURY_JOINT_WEIGHT * (postJoint / 100) + glycogenInjuryBonus) *
    modeRiskMultiplier;

  const energyCost = isTimeBased
    ? (exercise.energyCostPerMinute ?? 10) * volumeUnits
    : (exercise.energyCostPerSet ?? 15) * volumeUnits;
  // 概算: 100kcal ≒ グリコーゲン6%相当の消費(簡易モデル)
  const glycogenCost = energyCost * 0.06;

  const aerobicLoadUnits = (exercise.aerobicLoad ?? 0) * volumeUnits * baseIntensity;

  return { fitnessImpulse, fatigueImpulse, glycogenCost, injuryRiskScore, aerobicLoadUnits };
}

export function sumInjuryRiskBoosts(supplements: Supplement[]): number {
  return sumEffect(supplements, (s) => s.effects.injuryRiskDelta);
}
