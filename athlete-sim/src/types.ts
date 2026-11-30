export type FitnessAxis =
  | "maxStrength"
  | "power"
  | "hypertrophy"
  | "vo2max"
  | "anaerobicCapacity"
  | "skill";

export type FatigueAxis = "cnsFatigue" | "muscleDamage" | "jointStress";

export type FitnessState = Record<FitnessAxis, number>;
export type FatigueState = Record<FatigueAxis, number>;

export type IntensityMode = "conservative" | "standard" | "overreach";

export type ForceVelocityProfile = "force" | "power" | "velocity" | "endurance";

export type ExerciseType = "resistance" | "aerobic" | "plyometric" | "skill";

export interface Exercise {
  id: string;
  name: string;
  type: ExerciseType;
  forceVelocity: ForceVelocityProfile;
  primaryMuscles: string[];
  secondaryMuscles: string[];
  /** 0-1: CNS（神経系）疲労度 */
  cnsLoad: number;
  /** 0-1: 筋損傷度 */
  muscleDamage: number;
  /** 0-1: 関節/腱ストレス */
  jointStress: number;
  /** 0=公営体育館, 1=24時間ジム, 2=競技専門道場 */
  gymRankRequired: number;
  /** 各Fitness軸への刺激の重み（0-1目安、複数軸に非ゼロを持てる） */
  fitnessWeights: Partial<FitnessState>;
  /** レジスタンス種目: 1セットあたりの概算消費kcal */
  energyCostPerSet?: number;
  /** 持久/技術種目: 1分あたりの概算消費kcal */
  energyCostPerMinute?: number;
  /** 0-1: この種目が有酸素的にどの程度「干渉効果」の原因になるか */
  aerobicLoad?: number;
  notes?: string;
}

export interface ExerciseMaster {
  version: string;
  fitnessAxes: FitnessAxis[];
  exercises: Exercise[];
}

export interface SupplementEffects {
  proteinSynthesisMultiplier?: number;
  highIntensityOutputMultiplier?: number;
  bodyWeightDeltaKg?: number;
  injuryRiskDelta?: number;
  cnsOutputMultiplier?: number;
  sleepQualityPenaltyIfLateIntake?: number;
  anaerobicBufferMultiplier?: number;
  glycogenRefillBonus?: number;
}

export interface Supplement {
  id: string;
  name: string;
  effects: SupplementEffects;
  notes?: string;
}

export interface SupplementMaster {
  version: string;
  supplements: Supplement[];
}

/** 1種目分のその日のセッション内容。レジスタンス系はsets、持久/技術系はminutesを使う */
export interface SessionItem {
  exerciseId: string;
  mode: IntensityMode;
  sets?: number;
  minutes?: number;
  /** 遅い時間帯(夜)の摂取か。カフェインの睡眠ペナルティ判定に使う */
  lateInTheDay?: boolean;
}

export interface DayInput {
  sessions: SessionItem[];
  /** 前夜の睡眠品質 0-1。当日の回復速度に影響 */
  sleepQuality: number;
  /** 当日の糖質摂取(g)。グリコーゲン回復に使う */
  carbIntakeGrams: number;
  /** 当日のカロリー収支(kcal)。維持カロリーからの差(+surplus/-deficit)。体重変動に使う */
  calorieBalanceKcal?: number;
  /** 当日摂取したサプリID */
  supplementIds?: string[];
  isDeload?: boolean;
}

export interface InjuryEvent {
  day: number;
  exerciseId: string;
  riskScore: number;
  cause: string;
}

export interface AthleteState {
  day: number;
  fitness: FitnessState;
  fatigue: FatigueState;
  /** 0-100: グリコーゲン残量(%) */
  glycogen: number;
  bodyWeightKg: number;
  /** 0-100: 水分状態(%). 100=通常のフル水分 */
  hydrationPct: number;
  /** 直近の有酸素負荷のEMA。干渉効果の計算に使う */
  aerobicLoadEma: number;
  injuryEvents: InjuryEvent[];
}

export interface StimulusResult {
  fitnessImpulse: Partial<FitnessState>;
  fatigueImpulse: Partial<FatigueState>;
  glycogenCost: number;
  injuryRiskScore: number;
  aerobicLoadUnits: number;
}

export interface DaySummary {
  day: number;
  form: number;
  fitness: FitnessState;
  fatigue: FatigueState;
  glycogen: number;
  bodyWeightKg: number;
  hydrationPct: number;
  injuryTriggeredToday: boolean;
  maxInjuryRiskToday: number;
}
