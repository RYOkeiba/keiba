import { getSport } from "./data.js";
import { currentNutritionEffects, applyMatchOutcome } from "./economy.js";
import { stepGameDay } from "./gameState.js";
import { computeForm } from "./adaptation.js";
import { simulateMatch } from "./matchSimulator.js";
import { applyWaterCut } from "./weightCut.js";
import { OPPONENT_PRESETS } from "./opponents.js";
import {
  DQ_RANKING_PENALTY,
  MAX_WEEKS_AHEAD,
  MIN_WEEKS_AHEAD,
  OVERWEIGHT_DQ_THRESHOLD_FRACTION,
  OVERWEIGHT_PENALTY_FINE_RATIO,
  PEAKING_RISK_CNS_FATIGUE_THRESHOLD,
  PEAKING_RISK_JOINT_STRESS_THRESHOLD,
  PEAKING_WATCH_DAYS_REMAINING_THRESHOLD,
  PENALTY_RANKING_PENALTY,
} from "./pdca5Constants.js";
import type {
  AthleteState,
  CutAggressiveness,
  DaySummary,
  EconomyState,
  FightEntry,
  FightResolution,
  GameState,
  JobOutcome,
  SessionItem,
} from "./types.js";
import type { GameDayInput } from "./gameState.js";

export interface BookFightEntryParams {
  sportId: string;
  weightClassId: string;
  opponentKey: string;
  weeksAhead: number;
  cutPlanned: CutAggressiveness;
  dietPaceKcalPerDay: number;
  reHydrationHours: number;
}

export interface BookFightEntryResult {
  success: boolean;
  reason?: string;
}

/**
 * 試合を事前エントリーする(同時に1件のみ、2〜6週間後を指定可能)。
 * `weightClassId`は`sport.weightClasses`に実在するものだけ受理する。
 */
export function bookFightEntry(
  economy: EconomyState,
  currentDay: number,
  params: BookFightEntryParams,
): { economy: EconomyState; result: BookFightEntryResult } {
  if (economy.upcomingFightEntry) {
    return { economy, result: { success: false, reason: "既に試合がエントリー済みです" } };
  }
  if (params.weeksAhead < MIN_WEEKS_AHEAD || params.weeksAhead > MAX_WEEKS_AHEAD) {
    return {
      economy,
      result: {
        success: false,
        reason: `エントリーは${MIN_WEEKS_AHEAD}〜${MAX_WEEKS_AHEAD}週間後のみ可能です`,
      },
    };
  }
  const sport = getSport(params.sportId);
  if (!sport.weightClasses || !sport.weightClasses.some((wc) => wc.id === params.weightClassId)) {
    return { economy, result: { success: false, reason: "この競技には指定された階級がありません" } };
  }
  if (!OPPONENT_PRESETS[params.opponentKey]) {
    return { economy, result: { success: false, reason: `存在しない対戦相手: ${params.opponentKey}` } };
  }

  const entry: FightEntry = {
    entryDay: currentDay,
    fightDay: currentDay + params.weeksAhead * 7,
    sportId: params.sportId,
    weightClassId: params.weightClassId,
    opponentKey: params.opponentKey,
    cutPlanned: params.cutPlanned,
    dietPaceKcalPerDay: params.dietPaceKcalPerDay,
    reHydrationHours: params.reHydrationHours,
  };
  return { economy: { ...economy, upcomingFightEntry: entry }, result: { success: true } };
}

/** 予約済みの試合エントリーをキャンセルする(ペナルティなし) */
export function cancelFightEntry(economy: EconomyState): EconomyState {
  return { ...economy, upcomingFightEntry: undefined };
}

export function daysUntilFight(entry: FightEntry, currentDay: number): number {
  return entry.fightDay - currentDay;
}

export function isFightDayReached(entry: FightEntry, currentDay: number): boolean {
  return currentDay >= entry.fightDay;
}

/**
 * 現在の減量ペースを維持した場合の、試合日時点での構造体重(水抜き前)の見込みを返す
 * (PDCA#1の`updateBodyWeight`と同じ7700kcal≒1kgモデルを使った単純な線形予測)。
 */
export function projectWeightAtFightDay(entry: FightEntry, currentBodyWeightKg: number, currentDay: number): number {
  const daysRemaining = Math.max(0, entry.fightDay - currentDay);
  return currentBodyWeightKg + (entry.dietPaceKcalPerDay / 7700) * daysRemaining;
}

export type PeakingStatus = "good" | "watch" | "risk";

/**
 * 疲労状態(CNS疲労・関節ストレス)と試合までの残り日数から、ピーキング状態を簡易判定する。
 * 疲労が高く残り日数も少ない(回復の余裕がない)→"risk"、疲労は高いが時間に余裕がある→"watch"、
 * それ以外→"good"。
 */
export function predictPeakingStatus(athlete: AthleteState, daysRemaining: number): PeakingStatus {
  const highFatigue =
    athlete.fatigue.cnsFatigue > PEAKING_RISK_CNS_FATIGUE_THRESHOLD ||
    athlete.fatigue.jointStress > PEAKING_RISK_JOINT_STRESS_THRESHOLD;
  if (!highFatigue) return "good";
  return daysRemaining <= PEAKING_WATCH_DAYS_REMAINING_THRESHOLD ? "risk" : "watch";
}

/**
 * 試合日の自動解決: 計量(水抜き適用)→階級判定(パス/ペナルティ/失格)→(失格でなければ)試合実行
 * →経済反映、までを一気通貫で行う。呼び出し時点で`economy.upcomingFightEntry`が
 * セットされていることを前提とする。
 */
export function resolveFightDay(state: GameState): { state: GameState; resolution: FightResolution } {
  const entry = state.economy.upcomingFightEntry;
  if (!entry) {
    throw new Error("resolveFightDay: upcomingFightEntryが設定されていません");
  }
  const sport = getSport(entry.sportId);
  const weightClass = (sport.weightClasses ?? []).find((wc) => wc.id === entry.weightClassId);
  if (!weightClass) {
    throw new Error(`resolveFightDay: 階級が見つかりません(${entry.sportId}/${entry.weightClassId})`);
  }

  const weighIn = applyWaterCut(state.athlete.bodyWeightKg, entry.cutPlanned);
  const overFraction = (weighIn.weighInWeightKg - weightClass.maxWeightKg) / weightClass.maxWeightKg;

  let economy: EconomyState = { ...state.economy, upcomingFightEntry: undefined };

  if (overFraction > OVERWEIGHT_DQ_THRESHOLD_FRACTION) {
    // 失格: 試合は行われない
    economy = {
      ...economy,
      rankingPointsBySport: {
        ...economy.rankingPointsBySport,
        [entry.sportId]: Math.max(0, (economy.rankingPointsBySport[entry.sportId] ?? 0) + DQ_RANKING_PENALTY),
      },
    };
    return {
      state: { ...state, economy },
      resolution: {
        passedWeighIn: false,
        weighInWeightKg: weighIn.weighInWeightKg,
        weightLimitKg: weightClass.maxWeightKg,
        disqualified: true,
        penaltyYen: 0,
        matchOutcome: undefined,
      },
    };
  }

  const overweightPenalty = overFraction > 0;
  const opponent = OPPONENT_PRESETS[entry.opponentKey];
  const nutrition = currentNutritionEffects(economy);

  const outcome = simulateMatch(state.athlete, {
    day: state.athlete.day,
    sport,
    opponent,
    weightCut: { hydrationPctAtWeighIn: weighIn.hydrationPctAtWeighIn, reHydrationHours: entry.reHydrationHours },
    weightCutSideEffectReduction: nutrition.weightCutSideEffectReduction,
  });

  economy = applyMatchOutcome(economy, state.athlete.day, entry.sportId, opponent.name, outcome);

  let penaltyYen = 0;
  if (overweightPenalty) {
    penaltyYen = Math.round(sport.basePrizeMoneyYen * OVERWEIGHT_PENALTY_FINE_RATIO);
    economy = {
      ...economy,
      moneyYen: Math.max(0, economy.moneyYen - penaltyYen),
      rankingPointsBySport: {
        ...economy.rankingPointsBySport,
        [entry.sportId]: Math.max(0, (economy.rankingPointsBySport[entry.sportId] ?? 0) + PENALTY_RANKING_PENALTY),
      },
    };
  }

  return {
    state: { ...state, economy },
    resolution: {
      passedWeighIn: !overweightPenalty,
      weighInWeightKg: weighIn.weighInWeightKg,
      weightLimitKg: weightClass.maxWeightKg,
      disqualified: false,
      penaltyYen,
      matchOutcome: outcome,
    },
  };
}

export interface StepGameDayWithFightCampResult {
  state: GameState;
  summary: DaySummary;
  blockedSessions: SessionItem[];
  jobOutcome?: JobOutcome;
  fightResolution?: FightResolution;
}

/**
 * PDCA#2の`stepGameDay()`(gameState.ts)をそのまま呼び出すラッパー。
 * エントリーが有効かつ試合日未到達なら、当日の`calorieBalanceKcal`をエントリーの
 * 減量ペースで上書きしてから渡す。呼び出し後、試合日に到達していれば同じ呼び出しの中で
 * 自動的に`resolveFightDay()`まで行う。
 */
export function stepGameDayWithFightCamp(state: GameState, input: GameDayInput): StepGameDayWithFightCampResult {
  const entry = state.economy.upcomingFightEntry;
  const effectiveInput: GameDayInput =
    entry && state.athlete.day < entry.fightDay
      ? { ...input, calorieBalanceKcal: entry.dietPaceKcalPerDay }
      : input;

  const dayResult = stepGameDay(state, effectiveInput);
  let nextState = dayResult.state;
  let fightResolution: FightResolution | undefined;

  const activeEntry = nextState.economy.upcomingFightEntry;
  if (activeEntry && isFightDayReached(activeEntry, nextState.athlete.day)) {
    const resolved = resolveFightDay(nextState);
    nextState = resolved.state;
    fightResolution = resolved.resolution;
  }

  return {
    state: nextState,
    summary: { ...dayResult.summary, form: computeForm(nextState.athlete) },
    blockedSessions: dayResult.blockedSessions,
    jobOutcome: dayResult.jobOutcome,
    fightResolution,
  };
}
