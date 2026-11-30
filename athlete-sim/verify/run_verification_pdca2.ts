/**
 * PDCA#2 科学的・経済的妥当性の自動検証スクリプト。
 * ここでの数値がこのエンジンの挙動の「正」であり、HANDOVER.md/PDCA_LOG.mdの
 * 合格基準に対してPASS/FAILを機械的に判定する。
 *
 * 実行: npm run verify:pdca2 (事前に npm run build が必要。npm run verify は両方を実行する)
 */
import { createInitialAthlete } from "../src/adaptation.js";
import { getExercise } from "../src/data.js";
import { createInitialEconomy, filterSessionsByGymRank, purchaseUpgrade } from "../src/economy.js";
import { createInitialGameState, stepGameDay } from "../src/gameState.js";
import { simulateMatch } from "../src/matchSimulator.js";
import { deserializeGameState, serializeGameState } from "../src/save.js";
import type { AthleteState, FitnessState, GameState, OpponentProfile, SessionItem, Sport } from "../src/types.js";
import { zeroFatigue, zeroFitness } from "../src/adaptation.js";
import { loadSportMaster } from "../src/data.js";

let failureCount = 0;

function assertTrue(label: string, condition: boolean, detail: string): void {
  const status = condition ? "PASS" : "FAIL";
  if (!condition) failureCount++;
  console.log(`[${status}] ${label} — ${detail}`);
}

function fmt(n: number): string {
  return n.toFixed(2);
}

function athleteWithFitness(overrides: Partial<FitnessState>, bodyWeightKg = 70): AthleteState {
  const a = createInitialAthlete(bodyWeightKg);
  return { ...a, fitness: { ...zeroFitness(), ...overrides }, fatigue: zeroFatigue() };
}

function getSport(id: string): Sport {
  const sport = loadSportMaster().sports.find((s) => s.id === id);
  if (!sport) throw new Error(`sport not found: ${id}`);
  return sport;
}

// ---------------------------------------------------------------------------
// 検証1: 試合バランス(フィットネスで明確に優位な側が勝つ)
// ---------------------------------------------------------------------------
function verify1_matchBalance(): void {
  console.log("\n=== 検証1: 試合バランス（フィットネス優位側が勝つ） ===");

  const strongAthlete = athleteWithFitness({
    maxStrength: 80,
    power: 70,
    hypertrophy: 50,
    vo2max: 60,
    anaerobicCapacity: 60,
    skill: 70,
  });
  const weakAthlete = athleteWithFitness({
    maxStrength: 20,
    power: 15,
    hypertrophy: 10,
    vo2max: 15,
    anaerobicCapacity: 15,
    skill: 15,
  });
  const opponent: OpponentProfile = {
    name: "標準的な対戦相手",
    fitness: {
      maxStrength: 45,
      power: 40,
      hypertrophy: 30,
      vo2max: 35,
      anaerobicCapacity: 35,
      skill: 40,
    },
    conditionScore: 1.0,
  };

  for (const sportId of ["mma", "powerlifting", "track_100m", "judo", "boxing", "track_3000m"]) {
    const sport = getSport(sportId);
    const strongOutcome = simulateMatch(strongAthlete, { day: 1, sport, opponent });
    const weakOutcome = simulateMatch(weakAthlete, { day: 1, sport, opponent });
    console.log(
      `  [${sport.name}] 強者スコア=${fmt(strongOutcome.athleteScore)}(${strongOutcome.won ? "勝" : "敗"}) / ` +
        `弱者スコア=${fmt(weakOutcome.athleteScore)}(${weakOutcome.won ? "勝" : "敗"}) / 相手スコア=${fmt(strongOutcome.opponentScore)}`,
    );
    assertTrue(
      `[${sport.name}] 明確に優位なフィットネスを持つ側が勝利する`,
      strongOutcome.won === true,
      `athleteScore=${fmt(strongOutcome.athleteScore)} > opponentScore=${fmt(strongOutcome.opponentScore)}`,
    );
    assertTrue(
      `[${sport.name}] 明確に劣るフィットネスの側は敗北する`,
      weakOutcome.won === false,
      `athleteScore=${fmt(weakOutcome.athleteScore)} < opponentScore=${fmt(weakOutcome.opponentScore)}`,
    );
  }
}

// ---------------------------------------------------------------------------
// 検証2: 減量(水抜き)と試合パフォーマンスの連動
// ---------------------------------------------------------------------------
function verify2_weightCutAffectsMatch(): void {
  console.log("\n=== 検証2: 水抜き減量が試合結果に連動する ===");

  const athlete = athleteWithFitness({
    maxStrength: 50,
    power: 55,
    hypertrophy: 30,
    vo2max: 45,
    anaerobicCapacity: 50,
    skill: 55,
  });
  const sport = getSport("mma");
  // 相手のレーティングを「水抜きなしなら勝てるが、急激な水抜きをすると負ける」水準
  // (= 自分の水抜きなしレーティングの85%)に設定する
  const opponent: OpponentProfile = {
    name: "強豪ファイター",
    fitness: zeroFitness(),
    conditionScore: 1.0,
  };
  const scaledOpponentFitness: FitnessState = { ...zeroFitness() };
  for (const axis of Object.keys(sport.statWeights) as (keyof FitnessState)[]) {
    scaledOpponentFitness[axis] = athlete.fitness[axis] * 0.85;
  }
  opponent.fitness = scaledOpponentFitness;

  const noCutOutcome = simulateMatch(athlete, { day: 1, sport, opponent });
  const aggressiveCutOutcome = simulateMatch(athlete, {
    day: 1,
    sport,
    opponent,
    weightCut: { hydrationPctAtWeighIn: 44, reHydrationHours: 20 }, // PDCA#1のaggressiveカット相当
  });

  console.log(
    `  水抜きなし: athleteScore=${fmt(noCutOutcome.athleteScore)} opponentScore=${fmt(noCutOutcome.opponentScore)} → ${noCutOutcome.won ? "勝利" : "敗北"}`,
  );
  console.log(
    `  急激な水抜き: athleteScore=${fmt(aggressiveCutOutcome.athleteScore)} opponentScore=${fmt(aggressiveCutOutcome.opponentScore)} → ${aggressiveCutOutcome.won ? "勝利" : "敗北"}`,
  );

  assertTrue("水抜きなしでは同条件の相手に勝利する", noCutOutcome.won === true, `won=${noCutOutcome.won}`);
  assertTrue(
    "急激な水抜きをすると同条件の相手に敗北する(試合当日パフォーマンス低下が勝敗に反映される)",
    aggressiveCutOutcome.won === false,
    `won=${aggressiveCutOutcome.won}`,
  );
  assertTrue(
    "水抜きによってレーティング自体が低下している",
    aggressiveCutOutcome.athleteScore < noCutOutcome.athleteScore,
    `aggressive=${fmt(aggressiveCutOutcome.athleteScore)} < noCut=${fmt(noCutOutcome.athleteScore)}`,
  );
}

// ---------------------------------------------------------------------------
// 検証3: バイトのトレードオフが実際に効く
// ---------------------------------------------------------------------------
function verify3_jobTradeoffs(): void {
  console.log("\n=== 検証3: バイトのトレードオフが実際に効く ===");

  const baseState: GameState = createInitialGameState(70);
  // bench_press は gymRankRequired=0 なので、初期状態(公営体育館)でも実行できる
  const trainingSessions: SessionItem[] = [{ exerciseId: "bench_press", mode: "standard", sets: 3 }];

  const withoutJob = stepGameDay(baseState, {
    sessions: trainingSessions,
    sleepQuality: 0.7,
    carbIntakeGrams: 280,
  });
  const withMovingJob = stepGameDay(baseState, {
    sessions: trainingSessions,
    sleepQuality: 0.7,
    carbIntakeGrams: 280,
    jobId: "moving_company",
  });

  console.log(
    `  バイトなし: muscleDamage=${fmt(withoutJob.state.athlete.fatigue.muscleDamage)} jointStress=${fmt(withoutJob.state.athlete.fatigue.jointStress)} money=${withoutJob.state.economy.moneyYen}`,
  );
  console.log(
    `  引っ越し(肉体労働): muscleDamage=${fmt(withMovingJob.state.athlete.fatigue.muscleDamage)} jointStress=${fmt(withMovingJob.state.athlete.fatigue.jointStress)} money=${withMovingJob.state.economy.moneyYen}`,
  );

  assertTrue(
    "肉体労働バイトを行った日はmuscleDamageが明確に高く残る",
    withMovingJob.state.athlete.fatigue.muscleDamage > withoutJob.state.athlete.fatigue.muscleDamage,
    `with=${fmt(withMovingJob.state.athlete.fatigue.muscleDamage)} > without=${fmt(withoutJob.state.athlete.fatigue.muscleDamage)}`,
  );
  assertTrue(
    "肉体労働バイトを行った日はjointStressが明確に高く残る",
    withMovingJob.state.athlete.fatigue.jointStress > withoutJob.state.athlete.fatigue.jointStress,
    `with=${fmt(withMovingJob.state.athlete.fatigue.jointStress)} > without=${fmt(withoutJob.state.athlete.fatigue.jointStress)}`,
  );
  assertTrue(
    "バイトにより所持金が増える",
    withMovingJob.state.economy.moneyYen > withoutJob.state.economy.moneyYen,
    `with=${withMovingJob.state.economy.moneyYen} > without=${withoutJob.state.economy.moneyYen}`,
  );

  // 深夜バイトの翌日は、睡眠品質ペナルティが(ユーザー入力でなく)自動的にかかる。
  // 差が見えるようにするため、1日目にトレーニングでcnsFatigueを積んでおき、
  // 2日目はレスト(新規刺激なし)にして「睡眠による回復速度の差」だけを見る。
  const day1WithNightShift = stepGameDay(baseState, {
    sessions: trainingSessions,
    sleepQuality: 0.7,
    carbIntakeGrams: 280,
    jobId: "night_convenience",
  });
  const restDayInput = { sessions: [] as SessionItem[], sleepQuality: 0.7, carbIntakeGrams: 280 };
  const nextDayAfterNightShift = stepGameDay(day1WithNightShift.state, restDayInput);
  const controlState: GameState = {
    ...day1WithNightShift.state,
    economy: { ...day1WithNightShift.state.economy, pendingSleepQualityPenalty: 0 },
  };
  const nextDayWithoutPenalty = stepGameDay(controlState, restDayInput);

  console.log(
    `  深夜バイト翌日(ペナルティ有): CNS疲労=${fmt(nextDayAfterNightShift.state.athlete.fatigue.cnsFatigue)} / ` +
      `同条件(ペナルティ無しの対照): CNS疲労=${fmt(nextDayWithoutPenalty.state.athlete.fatigue.cnsFatigue)}`,
  );
  assertTrue(
    "深夜バイトの翌日は、ユーザー入力を変えなくても睡眠ペナルティが自動適用され、CNS疲労がより高く残る",
    nextDayAfterNightShift.state.athlete.fatigue.cnsFatigue > nextDayWithoutPenalty.state.athlete.fatigue.cnsFatigue,
    `withPenalty=${fmt(nextDayAfterNightShift.state.athlete.fatigue.cnsFatigue)} > withoutPenalty=${fmt(nextDayWithoutPenalty.state.athlete.fatigue.cnsFatigue)}`,
  );
}

// ---------------------------------------------------------------------------
// 検証4: アップグレードの実効果
// ---------------------------------------------------------------------------
function verify4_upgradesHaveRealEffect(): void {
  console.log("\n=== 検証4: アップグレードの実効果 ===");

  const neckHarnessSession: SessionItem = { exerciseId: "neck_harness", mode: "standard", sets: 2 };

  const { allowed: allowedAtPublicGym, blocked: blockedAtPublicGym } = filterSessionsByGymRank(
    [neckHarnessSession],
    0,
    getExercise,
  );
  assertTrue(
    "公営体育館(gymRank=0)ではネックハーネス(gymRankRequired=2)は実行不可",
    allowedAtPublicGym.length === 0 && blockedAtPublicGym.length === 1,
    `allowed=${allowedAtPublicGym.length}, blocked=${blockedAtPublicGym.length}`,
  );

  let economy = createInitialEconomy(1000000);
  const step1 = purchaseUpgrade(economy, "gym", 1);
  assertTrue(
    "資金が十分あれば24時間ジム(tier1)を購入できる",
    step1.result.success === true,
    `success=${step1.result.success}, money=${step1.result.newMoneyYen}`,
  );
  economy = step1.economy;
  const step2 = purchaseUpgrade(economy, "gym", 2);
  assertTrue(
    "続けて競技専門道場(tier2)を購入できる",
    step2.result.success === true,
    `success=${step2.result.success}, money=${step2.result.newMoneyYen}`,
  );
  economy = step2.economy;

  const { allowed: allowedAtDojo, blocked: blockedAtDojo } = filterSessionsByGymRank(
    [neckHarnessSession],
    2,
    getExercise,
  );
  assertTrue(
    "専門道場(gymRank=2)にアップグレード後はネックハーネスが実行可能になる",
    allowedAtDojo.length === 1 && blockedAtDojo.length === 0,
    `allowed=${allowedAtDojo.length}, blocked=${blockedAtDojo.length}`,
  );

  const expectedMoney = 1000000 - 150000 - 600000;
  assertTrue(
    "購入ごとに所持金が正しく減算されている",
    economy.moneyYen === expectedMoney,
    `moneyYen=${economy.moneyYen} === expected=${expectedMoney}`,
  );

  const poorEconomy = createInitialEconomy(1000);
  const rejected = purchaseUpgrade(poorEconomy, "gym", 1);
  assertTrue(
    "残高不足の場合は購入が拒否され、所持金も変化しない",
    rejected.result.success === false && rejected.economy.moneyYen === 1000,
    `success=${rejected.result.success}, money=${rejected.economy.moneyYen}`,
  );
}

// ---------------------------------------------------------------------------
// 検証5: セーブ/ロードの忠実性
// ---------------------------------------------------------------------------
function verify5_saveLoadFidelity(): void {
  console.log("\n=== 検証5: セーブ/ロードの忠実性 ===");

  function buildDayInput(i: number) {
    if (i % 4 === 0) {
      return { sessions: [], sleepQuality: 0.7, carbIntakeGrams: 250, jobId: "night_convenience" };
    }
    if (i % 3 === 0) {
      return { sessions: [], sleepQuality: 0.75, carbIntakeGrams: 260, jobId: "moving_company" };
    }
    return {
      sessions: [{ exerciseId: "bench_press", mode: "standard" as const, sets: 3 }],
      sleepQuality: 0.7,
      carbIntakeGrams: 280,
    };
  }

  // (a) 10日分を通しで進める
  let continuousState = createInitialGameState(70, 80000);
  for (let i = 0; i < 10; i++) {
    continuousState = stepGameDay(continuousState, buildDayInput(i)).state;
  }

  // (b) 5日進めてセーブ→ロードしてから残り5日を進める
  let splitState = createInitialGameState(70, 80000);
  for (let i = 0; i < 5; i++) {
    splitState = stepGameDay(splitState, buildDayInput(i)).state;
  }
  const saved = serializeGameState(splitState, new Date("2026-01-01T00:00:00Z"));
  const reloaded = deserializeGameState(saved);
  let continuedAfterLoad = reloaded;
  for (let i = 5; i < 10; i++) {
    continuedAfterLoad = stepGameDay(continuedAfterLoad, buildDayInput(i)).state;
  }

  const a = JSON.stringify(continuousState);
  const b = JSON.stringify(continuedAfterLoad);

  console.log(
    `  通しで10日: day=${continuousState.athlete.day}, fitness.hypertrophy=${fmt(continuousState.athlete.fitness.hypertrophy)}, money=${continuousState.economy.moneyYen}`,
  );
  console.log(
    `  5日目でセーブ/ロード→残り5日: day=${continuedAfterLoad.athlete.day}, fitness.hypertrophy=${fmt(continuedAfterLoad.athlete.fitness.hypertrophy)}, money=${continuedAfterLoad.economy.moneyYen}`,
  );

  assertTrue(
    "セーブ/ロードを挟んでも、挟まなかった場合とGameStateが完全一致する(JSON往復でドリフトしない)",
    a === b,
    a === b ? "完全一致" : "不一致(詳細はJSON文字列比較で確認)",
  );
}

verify1_matchBalance();
verify2_weightCutAffectsMatch();
verify3_jobTradeoffs();
verify4_upgradesHaveRealEffect();
verify5_saveLoadFidelity();

console.log("\n=================================================");
if (failureCount === 0) {
  console.log("TOTAL RESULT: ALL PASS (0 failures)");
  process.exit(0);
} else {
  console.log(`TOTAL RESULT: ${failureCount} FAILURE(S)`);
  process.exit(1);
}
