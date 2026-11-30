import type { Supplement } from "./types.js";
import { GLYCOGEN_CARB_REFILL_PER_GRAM, GLYCOGEN_MAX } from "./constants.js";

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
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
 * グリコーゲン残量(%)を更新する。
 * トレ・有酸素による消費(glycogenCostTotal)を減算し、糖質摂取(炭水化物g)に応じて回復させる。
 * マルトデキストリンはトレ前グリコーゲン充填の効率を上げる(glycogenRefillBonus)。
 */
export function updateGlycogen(
  prevGlycogenPct: number,
  glycogenCostTotal: number,
  carbIntakeGrams: number,
  activeSupplements: Supplement[],
): number {
  const refillBonus = sumEffect(activeSupplements, (s) => s.effects.glycogenRefillBonus);
  const refill = carbIntakeGrams * GLYCOGEN_CARB_REFILL_PER_GRAM * (1 + refillBonus);
  return clamp(prevGlycogenPct - glycogenCostTotal + refill, 0, GLYCOGEN_MAX);
}

/**
 * カロリー収支(kcal/日)から体重(kg)変動を見積もる(簡易: 7700kcal ≒ 体脂肪1kg)。
 * 返る値は「構造的な」体重で、クレアチン等の水分貯留による見た目の体重増は含まない
 * (computeDisplayWeightKg で別途加算し、摂取をやめれば自然に元へ戻る仕組みにしている)。
 */
export function updateBodyWeight(prevWeightKg: number, calorieBalanceKcal: number): number {
  return prevWeightKg + calorieBalanceKcal / 7700;
}

/** その日摂取中のサプリによる水分貯留等の「見た目の体重」補正を加えた表示用体重 */
export function computeDisplayWeightKg(structuralWeightKg: number, activeSupplements: Supplement[]): number {
  const bonus = sumEffect(activeSupplements, (s) => s.effects.bodyWeightDeltaKg);
  return structuralWeightKg + bonus;
}
