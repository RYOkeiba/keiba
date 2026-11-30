import type { FatigueAxis, FitnessAxis } from "./types.js";

/** フィットネス各軸の減衰時定数（日）。大きいほど抜けにくい（長く保持される） */
export const FITNESS_TAU: Record<FitnessAxis, number> = {
  maxStrength: 25,
  power: 15,
  hypertrophy: 40,
  vo2max: 20,
  anaerobicCapacity: 15,
  skill: 60,
};

/** 疲労各軸の減衰時定数（日）。フィットネスより必ず小さく（早く抜ける）設定する */
export const FATIGUE_TAU: Record<FatigueAxis, number> = {
  cnsFatigue: 5,
  muscleDamage: 7,
  jointStress: 12,
};

export const STIMULUS_SCALE = 1.0;
export const CNS_SCALE = 1.0;
export const MUSCLE_DAMAGE_SCALE = 1.0;
export const JOINT_STRESS_SCALE = 1.0;

/** 強度モード(RIR手入力の代替) → 内部的な実効強度係数 */
export const INTENSITY_FACTOR: Record<string, number> = {
  conservative: 0.75, // 堅実: RIR3相当、余力を残す
  standard: 0.92, // 標準: RIR1相当
  overreach: 1.15, // 限界突破: RIR0以下(強制レップ込み)相当、CNS・怪我リスク増
};

/** 干渉効果(Concurrent Training Effect)の強さ */
export const INTERFERENCE_COEF = 0.03;
export const AEROBIC_LOAD_EMA_DECAY = 0.8;

/** グリコーゲン */
export const GLYCOGEN_MAX = 100;
export const GLYCOGEN_LOW_THRESHOLD = 35;
export const GLYCOGEN_PERFORMANCE_PENALTY_COEF = 0.35;
export const GLYCOGEN_INJURY_RISK_BONUS = 0.25;
export const GLYCOGEN_CARB_REFILL_PER_GRAM = 0.08; // 1gの糖質 ≒ グリコーゲン0.08%相当(簡易)

/** 睡眠 */
export const SLEEP_CNS_RECOVERY_COEF = 0.35;
export const SLEEP_MUSCLE_RECOVERY_COEF = 0.20;
export const SLEEP_HYPERTROPHY_GAIN_BASE = 0.7;
export const SLEEP_HYPERTROPHY_GAIN_SLOPE = 0.6;

/** 怪我リスク */
export const INJURY_RISK_THRESHOLD = 0.3;
export const INJURY_CNS_WEIGHT = 0.5;
export const INJURY_JOINT_WEIGHT = 0.4;
export const INJURY_OVERREACH_EXPONENT = 1.6;

/** 減量・水抜き */
// 急速な水抜きで失った体水分は血管内補充だけなら速いが、細胞内液まで含めた
// 完全な再水分化には実際には24-48時間規模を要するとされるため、保守的に低めに設定する。
export const REHYDRATION_RATE_PER_HOUR = 1.0; // %/hour
export const STAMINA_DEHYDRATION_COEF = 0.9;
export const DURABILITY_DEHYDRATION_COEF = 0.7;
export const CNS_OUTPUT_DEHYDRATION_COEF = 0.6;
