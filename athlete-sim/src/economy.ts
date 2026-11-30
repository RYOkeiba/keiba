import { getJob, getUpgradeCategory, getUpgradeTier, loadSupplementMaster } from "./data.js";
import type {
  EconomyState,
  Job,
  JobOutcome,
  MatchOutcome,
  PurchaseResult,
  SessionItem,
  UpgradeTier,
} from "./types.js";

export function createInitialEconomy(startingMoneyYen = 50000): EconomyState {
  return {
    moneyYen: startingMoneyYen,
    ownedUpgradeTiers: { gym: 0, bedding: 0, nutrition: 0 },
    supplementInventory: {},
    rankingPointsBySport: {},
    matchHistory: [],
    jobHistory: [],
    pendingSleepQualityPenalty: 0,
  };
}

/** 現在所有しているジム環境tierの gymRank(0=公営体育館,1=24時間ジム,2=専門道場) */
export function currentGymRank(economy: EconomyState): number {
  const tier = getUpgradeTier("gym", economy.ownedUpgradeTiers.gym ?? 0);
  return tier.gymRank ?? 0;
}

export function currentGymStimulusMultiplier(economy: EconomyState): number {
  const tier = getUpgradeTier("gym", economy.ownedUpgradeTiers.gym ?? 0);
  return tier.stimulusMultiplier ?? 1.0;
}

export function currentSleepQualityCap(economy: EconomyState): number {
  const tier = getUpgradeTier("bedding", economy.ownedUpgradeTiers.bedding ?? 0);
  return tier.sleepQualityCap ?? 1.0;
}

export function currentNutritionEffects(economy: EconomyState): {
  proteinSynthesisMultiplier: number;
  glycogenRefillEfficiency: number;
  weightCutSideEffectReduction: number;
} {
  const tier = getUpgradeTier("nutrition", economy.ownedUpgradeTiers.nutrition ?? 0);
  return {
    proteinSynthesisMultiplier: tier.proteinSynthesisMultiplier ?? 1.0,
    glycogenRefillEfficiency: tier.glycogenRefillEfficiency ?? 1.0,
    weightCutSideEffectReduction: tier.weightCutSideEffectReduction ?? 0,
  };
}

/** 現在のジム設備ランクで実行可能/不可能なセッションに振り分ける */
export function filterSessionsByGymRank(
  sessions: SessionItem[],
  gymRank: number,
  getExerciseFn: (id: string) => { gymRankRequired: number },
): { allowed: SessionItem[]; blocked: SessionItem[] } {
  const allowed: SessionItem[] = [];
  const blocked: SessionItem[] = [];
  for (const session of sessions) {
    const exercise = getExerciseFn(session.exerciseId);
    if (exercise.gymRankRequired <= gymRank) {
      allowed.push(session);
    } else {
      blocked.push(session);
    }
  }
  return { allowed, blocked };
}

/** バイトの収入・肉体的/睡眠的トレードオフを計算する(状態の変更はしない: 純粋関数) */
export function computeJobOutcome(job: Job): JobOutcome {
  return {
    payYen: job.payYen,
    fatigueImpulse: { ...job.physicalLoad },
    sleepQualityPenaltyNextDay: job.sleepQualityPenaltyNextDay,
  };
}

export function workJob(economy: EconomyState, jobId: string, day: number): { economy: EconomyState; outcome: JobOutcome } {
  const job = getJob(jobId);
  const outcome = computeJobOutcome(job);
  const nextEconomy: EconomyState = {
    ...economy,
    moneyYen: economy.moneyYen + outcome.payYen,
    jobHistory: [...economy.jobHistory, { day, jobId, payYen: outcome.payYen }],
  };
  return { economy: nextEconomy, outcome };
}

function tryPurchase(economy: EconomyState, costYen: number): PurchaseResult & { economy?: EconomyState } {
  if (economy.moneyYen < costYen) {
    return { success: false, reason: "資金不足", newMoneyYen: economy.moneyYen };
  }
  return { success: true, newMoneyYen: economy.moneyYen - costYen };
}

/** ジム/寝具/食事のアップグレードを1段階購入する(現在tierの次のtierのみ購入可能) */
export function purchaseUpgrade(
  economy: EconomyState,
  categoryId: string,
  targetTier: number,
): { economy: EconomyState; result: PurchaseResult } {
  const category = getUpgradeCategory(categoryId);
  const currentTier = economy.ownedUpgradeTiers[categoryId] ?? 0;
  if (targetTier !== currentTier + 1) {
    const result: PurchaseResult = {
      success: false,
      reason: `tierは1段階ずつ購入する必要がある(現在tier=${currentTier}, 要求tier=${targetTier})`,
      newMoneyYen: economy.moneyYen,
    };
    return { economy, result };
  }
  const tierDef: UpgradeTier | undefined = category.tiers.find((t) => t.tier === targetTier);
  if (!tierDef) {
    return {
      economy,
      result: { success: false, reason: `存在しないtier: ${categoryId}#${targetTier}`, newMoneyYen: economy.moneyYen },
    };
  }
  const purchase = tryPurchase(economy, tierDef.costYen);
  if (!purchase.success) {
    return { economy, result: { success: false, reason: purchase.reason, newMoneyYen: purchase.newMoneyYen } };
  }
  const nextEconomy: EconomyState = {
    ...economy,
    moneyYen: purchase.newMoneyYen,
    ownedUpgradeTiers: { ...economy.ownedUpgradeTiers, [categoryId]: targetTier },
  };
  return { economy: nextEconomy, result: { success: true, newMoneyYen: purchase.newMoneyYen } };
}

export function purchaseSupplement(
  economy: EconomyState,
  supplementId: string,
  quantity: number,
): { economy: EconomyState; result: PurchaseResult } {
  const master = loadSupplementMaster();
  const supplement = master.supplements.find((s) => s.id === supplementId);
  if (!supplement) {
    return { economy, result: { success: false, reason: `存在しないサプリ: ${supplementId}`, newMoneyYen: economy.moneyYen } };
  }
  const totalCost = (supplement.priceYen ?? 0) * quantity;
  const purchase = tryPurchase(economy, totalCost);
  if (!purchase.success) {
    return { economy, result: { success: false, reason: purchase.reason, newMoneyYen: purchase.newMoneyYen } };
  }
  const nextEconomy: EconomyState = {
    ...economy,
    moneyYen: purchase.newMoneyYen,
    supplementInventory: {
      ...economy.supplementInventory,
      [supplementId]: (economy.supplementInventory[supplementId] ?? 0) + quantity,
    },
  };
  return { economy: nextEconomy, result: { success: true, newMoneyYen: purchase.newMoneyYen } };
}

/**
 * 試合シミュレーター(matchSimulator.ts)の結果を経済状態に反映する(賞金・ランキング・履歴)。
 * PDCA#3で新規追加: matchSimulator.ts自体は副作用のない純粋関数のままにしておき、
 * 結果の反映はこの関数(呼び出し側)に分離している。
 */
export function applyMatchOutcome(
  economy: EconomyState,
  day: number,
  sportId: string,
  opponentName: string,
  outcome: MatchOutcome,
): EconomyState {
  return {
    ...economy,
    moneyYen: economy.moneyYen + outcome.prizeMoneyYen,
    rankingPointsBySport: {
      ...economy.rankingPointsBySport,
      [sportId]: (economy.rankingPointsBySport[sportId] ?? 0) + outcome.rankingPointsDelta,
    },
    matchHistory: [
      ...economy.matchHistory,
      {
        day,
        sportId,
        opponentName,
        won: outcome.won,
        athleteScore: outcome.athleteScore,
        opponentScore: outcome.opponentScore,
        prizeMoneyYen: outcome.prizeMoneyYen,
        rankingPointsDelta: outcome.rankingPointsDelta,
      },
    ],
  };
}

/**
 * 在庫から1個消費する(在庫が無ければ何もしない)。PDCA#3で新規追加:
 * 購入したサプリを実際に使うと在庫が減る、という経済ループの一貫性のための関数。
 */
export function consumeSupplement(economy: EconomyState, supplementId: string): EconomyState {
  const current = economy.supplementInventory[supplementId] ?? 0;
  if (current <= 0) return economy;
  return {
    ...economy,
    supplementInventory: { ...economy.supplementInventory, [supplementId]: current - 1 },
  };
}
