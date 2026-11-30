import { competitionDayPerformance } from "./weightCut.js";
import { LOSER_PRIZE_MONEY_RATIO, LOSER_RANKING_POINTS_RATIO, MATCH_FATIGUE_PENALTY_COEF } from "./pdca2Constants.js";
import type { AthleteState, FitnessAxis, FitnessState, MatchOutcome, OpponentProfile, Sport } from "./types.js";

export interface WeightCutCondition {
  hydrationPctAtWeighIn: number;
  reHydrationHours: number;
}

/**
 * 階級制競技における試合当日のコンディション(0-1, 1.0が万全)を、
 * PDCA#1の `competitionDayPerformance` (水抜き・リハイドレーションモデル)から算出する。
 * 水抜きを行わない/階級制でない競技では1.0。
 * `weightCutSideEffectReduction`(栄養士監修ミールプラン等)は脱水による低下分を一部軽減する。
 */
export function computeConditionScore(
  sport: Sport,
  weightCut?: WeightCutCondition,
  weightCutSideEffectReduction = 0,
): number {
  if (!sport.hasWeightClass || !weightCut) return 1.0;
  const perf = competitionDayPerformance(weightCut.hydrationPctAtWeighIn, weightCut.reHydrationHours);
  if (weightCutSideEffectReduction > 0) {
    return perf.compositeScore + (1 - perf.compositeScore) * weightCutSideEffectReduction;
  }
  return perf.compositeScore;
}

function weightedFitnessScore(fitness: FitnessState, statWeights: Partial<FitnessState>): number {
  let score = 0;
  for (const [axis, weight] of Object.entries(statWeights) as [FitnessAxis, number][]) {
    score += fitness[axis] * weight;
  }
  return score;
}

/** 当日のCNS疲労が試合レーティングに与える減衰(高いほどパフォーマンスが落ちる) */
function fatiguePenaltyFactor(cnsFatigue: number): number {
  return 1 / (1 + MATCH_FATIGUE_PENALTY_COEF * cnsFatigue);
}

export function computeAthleteMatchRating(athlete: AthleteState, sport: Sport, conditionScore: number): number {
  const base = weightedFitnessScore(athlete.fitness, sport.statWeights);
  return base * fatiguePenaltyFactor(athlete.fatigue.cnsFatigue) * conditionScore;
}

export function computeOpponentMatchRating(opponent: OpponentProfile, sport: Sport): number {
  const base = weightedFitnessScore(opponent.fitness, sport.statWeights);
  return base * opponent.conditionScore;
}

export interface MatchSetup {
  day: number;
  sport: Sport;
  opponent: OpponentProfile;
  weightCut?: WeightCutCondition;
  weightCutSideEffectReduction?: number;
}

/**
 * 試合シミュレーション。RNGは使わず、フィットネス・疲労・(階級制なら)減量コンディションから
 * 決定的にレーティングを算出し、スコアの高い側が勝利する(結果の再現性・検証可能性を優先)。
 */
export function simulateMatch(athlete: AthleteState, setup: MatchSetup): MatchOutcome {
  const { sport, opponent, weightCut, weightCutSideEffectReduction = 0, day } = setup;

  const athleteConditionScore = computeConditionScore(sport, weightCut, weightCutSideEffectReduction);
  const athleteScore = computeAthleteMatchRating(athlete, sport, athleteConditionScore);
  const opponentScore = computeOpponentMatchRating(opponent, sport);

  const won = athleteScore > opponentScore;
  const margin = athleteScore - opponentScore;

  const prizeMoneyYen = Math.round(sport.basePrizeMoneyYen * (won ? 1 : LOSER_PRIZE_MONEY_RATIO));
  const rankingPointsDelta = Math.round(sport.baseRankingPoints * (won ? 1 : LOSER_RANKING_POINTS_RATIO));

  const log: string[] = [
    `Day${day}: ${sport.name} vs ${opponent.name}`,
    `  コンディション(自分)=${athleteConditionScore.toFixed(2)} / レーティング(自分)=${athleteScore.toFixed(2)} / レーティング(相手)=${opponentScore.toFixed(2)}`,
    won
      ? `  判定: 勝利 (差分+${margin.toFixed(2)}) — 賞金${prizeMoneyYen.toLocaleString()}円・ランキングポイント+${rankingPointsDelta}`
      : `  判定: 敗北 (差分${margin.toFixed(2)}) — 賞金${prizeMoneyYen.toLocaleString()}円・ランキングポイント+${rankingPointsDelta}`,
  ];

  return { won, athleteScore, opponentScore, prizeMoneyYen, rankingPointsDelta, log };
}
