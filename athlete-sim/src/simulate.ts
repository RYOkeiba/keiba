import { getExercise, getSupplement } from "./data.js";
import { computeForm, integrateDay } from "./adaptation.js";
import { updateBodyWeight, updateGlycogen } from "./recovery.js";
import { computeStimulus } from "./stimulus.js";
import { INJURY_RISK_THRESHOLD } from "./constants.js";
import type {
  AthleteState,
  DayInput,
  DaySummary,
  FatigueAxis,
  FatigueState,
  FitnessAxis,
  FitnessState,
} from "./types.js";

export interface StepDayResult {
  athlete: AthleteState;
  summary: DaySummary;
}

/**
 * 1日分のシミュレーションステップ。
 * 当日の全セッションの刺激を合算し、フィットネス-疲労理論の日次更新・
 * グリコーゲン・体重の更新を行う。RIRの手入力は要求せず、
 * 種目プリセット＋強度モード(堅実/標準/限界突破)＋現在の疲労/グリコーゲン状態から
 * 刺激量・怪我リスクを自動算出する。
 */
export function stepDay(athlete: AthleteState, input: DayInput): StepDayResult {
  const activeSupplements = (input.supplementIds ?? []).map(getSupplement);

  const totalFitnessImpulse: Partial<FitnessState> = {};
  const totalFatigueImpulse: Partial<FatigueState> = {};
  let totalGlycogenCost = 0;
  let totalAerobicLoadUnits = 0;
  let maxInjuryRiskToday = 0;
  let injuryTriggeredToday = false;
  let injuryExerciseId: string | undefined;

  for (const session of input.sessions) {
    const exercise = getExercise(session.exerciseId);
    const result = computeStimulus(exercise, session, athlete, activeSupplements);

    for (const axis of Object.keys(result.fitnessImpulse) as FitnessAxis[]) {
      totalFitnessImpulse[axis] = (totalFitnessImpulse[axis] ?? 0) + (result.fitnessImpulse[axis] ?? 0);
    }
    for (const axis of Object.keys(result.fatigueImpulse) as FatigueAxis[]) {
      totalFatigueImpulse[axis] = (totalFatigueImpulse[axis] ?? 0) + (result.fatigueImpulse[axis] ?? 0);
    }
    totalGlycogenCost += result.glycogenCost;
    totalAerobicLoadUnits += result.aerobicLoadUnits;

    if (result.injuryRiskScore > maxInjuryRiskToday) {
      maxInjuryRiskToday = result.injuryRiskScore;
      injuryExerciseId = session.exerciseId;
    }
    if (result.injuryRiskScore > INJURY_RISK_THRESHOLD) {
      injuryTriggeredToday = true;
    }
  }

  const integrated = integrateDay(
    athlete,
    totalFitnessImpulse,
    totalFatigueImpulse,
    totalAerobicLoadUnits,
    input.sleepQuality,
  );

  const glycogen = updateGlycogen(
    athlete.glycogen,
    totalGlycogenCost,
    input.carbIntakeGrams,
    activeSupplements,
  );
  const bodyWeightKg = updateBodyWeight(athlete.bodyWeightKg, input.calorieBalanceKcal ?? 0);

  const nextDay = athlete.day + 1;
  const nextAthlete: AthleteState = {
    ...integrated,
    day: nextDay,
    glycogen,
    bodyWeightKg,
    injuryEvents: injuryTriggeredToday
      ? [
          ...athlete.injuryEvents,
          {
            day: nextDay,
            exerciseId: injuryExerciseId ?? "unknown",
            riskScore: maxInjuryRiskToday,
            cause: "CNS疲労・関節ストレス・グリコーゲン枯渇の複合、または限界突破モードの連続実施",
          },
        ]
      : athlete.injuryEvents,
  };

  const summary: DaySummary = {
    day: nextDay,
    form: computeForm(nextAthlete),
    fitness: nextAthlete.fitness,
    fatigue: nextAthlete.fatigue,
    glycogen: nextAthlete.glycogen,
    bodyWeightKg: nextAthlete.bodyWeightKg,
    hydrationPct: nextAthlete.hydrationPct,
    injuryTriggeredToday,
    maxInjuryRiskToday,
  };

  return { athlete: nextAthlete, summary };
}

export function simulate(
  initialAthlete: AthleteState,
  days: DayInput[],
): { finalAthlete: AthleteState; log: DaySummary[] } {
  let athlete = initialAthlete;
  const log: DaySummary[] = [];
  for (const dayInput of days) {
    const { athlete: next, summary } = stepDay(athlete, dayInput);
    athlete = next;
    log.push(summary);
  }
  return { finalAthlete: athlete, log };
}
