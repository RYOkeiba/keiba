/** 階級制競技(MMA・柔道・ボクシング等)向けの減量・水抜きの強度 */
export type CutAggressiveness = "none" | "moderate" | "aggressive";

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
  priceYen?: number;
}

export interface SupplementMaster {
  version: string;
  supplements: Supplement[];
}

// ---------------------------------------------------------------------------
// PDCA#2: 試合シミュレーター・経済ループ・セーブ/ロード
// ---------------------------------------------------------------------------

export interface Job {
  id: string;
  name: string;
  payYen: number;
  hours: number;
  physicalLoad: { muscleDamage: number; jointStress: number };
  nightShift: boolean;
  sleepQualityPenaltyNextDay: number;
  notes?: string;
}

export interface JobMaster {
  version: string;
  jobs: Job[];
}

export interface UpgradeTier {
  tier: number;
  id: string;
  name: string;
  costYen: number;
  gymRank?: number;
  stimulusMultiplier?: number;
  sleepQualityCap?: number;
  cnsRecoveryBonusMultiplier?: number;
  proteinSynthesisMultiplier?: number;
  glycogenRefillEfficiency?: number;
  weightCutSideEffectReduction?: number;
  notes?: string;
}

export interface UpgradeCategory {
  id: string;
  name: string;
  tiers: UpgradeTier[];
}

export interface UpgradeMaster {
  version: string;
  categories: UpgradeCategory[];
}

/** 階級制競技の階級(PDCA#5) */
export interface WeightClass {
  id: string;
  name: string;
  maxWeightKg: number;
}

export type Sport = {
  id: string;
  name: string;
  category: "combat" | "strength" | "track";
  hasWeightClass: boolean;
  statWeights: Partial<FitnessState>;
  basePrizeMoneyYen: number;
  baseRankingPoints: number;
  notes?: string;
  /** hasWeightClass=trueの競技のみ持つ、選択可能な階級一覧(PDCA#5) */
  weightClasses?: WeightClass[];
};

export interface SportMaster {
  version: string;
  sports: Sport[];
}

/** 所持金・所有アップグレード・サプリ在庫・ランキング・試合履歴などの経済状態 */
export interface EconomyState {
  moneyYen: number;
  /** カテゴリID(gym/bedding/nutrition) → 現在所有しているtier番号 */
  ownedUpgradeTiers: Record<string, number>;
  /** サプリID → 在庫数 */
  supplementInventory: Record<string, number>;
  /** スポーツID → 累計ランキングポイント */
  rankingPointsBySport: Record<string, number>;
  matchHistory: MatchRecord[];
  jobHistory: JobRecord[];
  /** 前日の夜勤バイト等により、今日の睡眠品質から差し引かれるペナルティ(セーブ/ロード対象の状態) */
  pendingSleepQualityPenalty: number;
  /** 事前エントリー済みの試合(同時に1件のみ、PDCA#5) */
  upcomingFightEntry?: FightEntry;
}

/**
 * 事前エントリーした試合(ファイトキャンプ)。PDCA#5。
 * エントリーしてから`fightDay`までの間、`dietPaceKcalPerDay`が毎日自動適用され、
 * `fightDay`当日に`cutPlanned`(前日水抜き量)で計量を行う。
 */
export interface FightEntry {
  entryDay: number;
  fightDay: number;
  sportId: string;
  weightClassId: string;
  /** 対戦相手プリセットのキー(例: "新人"/"中堅"/"王者") */
  opponentKey: string;
  cutPlanned: CutAggressiveness;
  /** 試合日までの目標カロリー収支(kcal/日、負の値=減量方向)。毎日自動適用される */
  dietPaceKcalPerDay: number;
  /** 計量〜試合開始までのリハイドレーション時間(h) */
  reHydrationHours: number;
}

/** 試合日到達時の計量〜試合結果の一気通貫な解決結果。PDCA#5。 */
export interface FightResolution {
  passedWeighIn: boolean;
  weighInWeightKg: number;
  weightLimitKg: number;
  disqualified: boolean;
  penaltyYen: number;
  matchOutcome?: MatchOutcome;
}

export interface MatchRecord {
  day: number;
  sportId: string;
  opponentName: string;
  won: boolean;
  athleteScore: number;
  opponentScore: number;
  prizeMoneyYen: number;
  rankingPointsDelta: number;
}

export interface JobRecord {
  day: number;
  jobId: string;
  payYen: number;
}

/** 試合シミュレーターにおける対戦相手の簡易プロファイル */
export interface OpponentProfile {
  name: string;
  fitness: FitnessState;
  /** 階級制競技向け: 試合当日の複合コンディション(0-1, 1.0が万全) */
  conditionScore: number;
}

export interface MatchOutcome {
  won: boolean;
  athleteScore: number;
  opponentScore: number;
  prizeMoneyYen: number;
  rankingPointsDelta: number;
  log: string[];
}

export interface PurchaseResult {
  success: boolean;
  reason?: string;
  newMoneyYen: number;
}

export interface JobOutcome {
  payYen: number;
  fatigueImpulse: Pick<FatigueState, "muscleDamage" | "jointStress">;
  sleepQualityPenaltyNextDay: number;
}

/** AthleteState(PDCA#1) + EconomyState(PDCA#2) を束ねたセーブ/ロード対象の全体状態 */
export interface GameState {
  athlete: AthleteState;
  economy: EconomyState;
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
