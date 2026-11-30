/**
 * PDCA#5 (試合エントリー・ファイトキャンプ・減量ピーキング調整) の自動検証スクリプト。
 *
 * 実行: npm run verify:pdca5 (内部で tsc → node dist/verify/run_verification_pdca5.js)
 */
import { createInitialGameState } from "../src/gameState.js";
import { bookFightEntry, predictPeakingStatus, stepGameDayWithFightCamp } from "../src/fightCamp.js";
import type { GameState } from "../src/types.js";

let failureCount = 0;

function assertTrue(label: string, condition: boolean, detail: string): void {
  const status = condition ? "PASS" : "FAIL";
  if (!condition) failureCount++;
  console.log(`[${status}] ${label} — ${detail}`);
}

function fmt(n: number): string {
  return n.toFixed(3);
}

function restDay() {
  return { sessions: [], sleepQuality: 0.7, carbIntakeGrams: 250 };
}

// ---------------------------------------------------------------------------
// シナリオ1: エントリー後、減量ペースが試合日まで毎日自動適用され体重が変化する
// ---------------------------------------------------------------------------
function scenario1(): void {
  console.log("\n=== シナリオ1: 減量ペースの自動適用 ===");

  let state: GameState = createInitialGameState(70);
  const booking = bookFightEntry(state.economy, state.athlete.day, {
    sportId: "mma",
    weightClassId: "lightweight",
    opponentKey: "新人",
    weeksAhead: 6, // 42日後。今回の5日間では試合日に到達しない
    cutPlanned: "none",
    dietPaceKcalPerDay: -770, // -770kcal/日 = -0.1kg/日 (7700kcal≒1kg)
    reHydrationHours: 20,
  });
  assertTrue("エントリーが成功する", booking.result.success, JSON.stringify(booking.result));
  state = { ...state, economy: booking.economy };

  for (let i = 0; i < 5; i++) {
    const result = stepGameDayWithFightCamp(state, restDay());
    state = result.state;
  }

  const expectedWeight = 70 + (-770 / 7700) * 5; // 70 - 0.5 = 69.5
  console.log(`  5日後の体重=${fmt(state.athlete.bodyWeightKg)}kg (期待値=${fmt(expectedWeight)}kg)`);
  assertTrue(
    "減量ペースが毎日自動適用され、体重が期待通りに変化する",
    Math.abs(state.athlete.bodyWeightKg - expectedWeight) < 1e-6,
    `actual=${fmt(state.athlete.bodyWeightKg)}, expected=${fmt(expectedWeight)}`,
  );
  assertTrue(
    "エントリーは試合日未到達のため維持されたままである",
    state.economy.upcomingFightEntry !== undefined,
    `upcomingFightEntry=${JSON.stringify(state.economy.upcomingFightEntry)}`,
  );
}

// ---------------------------------------------------------------------------
// シナリオ2: 計量パス → 試合成立・賞金/ランキング反映・エントリークリア
// ---------------------------------------------------------------------------
function scenario2(): void {
  console.log("\n=== シナリオ2: 計量パス(階級上限以内) ===");

  let state: GameState = createInitialGameState(70);
  const moneyBefore = state.economy.moneyYen;
  const booking = bookFightEntry(state.economy, state.athlete.day, {
    sportId: "mma",
    weightClassId: "lightweight", // 上限70.3kg, 体重70kgのまま維持すればパス
    opponentKey: "新人",
    weeksAhead: 2, // 14日後
    cutPlanned: "none",
    dietPaceKcalPerDay: 0,
    reHydrationHours: 20,
  });
  state = { ...state, economy: booking.economy };

  let lastFightResolution;
  for (let i = 0; i < 14; i++) {
    const result = stepGameDayWithFightCamp(state, restDay());
    state = result.state;
    if (result.fightResolution) lastFightResolution = result.fightResolution;
  }

  console.log(
    `  計量結果: weighIn=${fmt(lastFightResolution?.weighInWeightKg ?? -1)}kg / limit=${fmt(lastFightResolution?.weightLimitKg ?? -1)}kg / ` +
      `passed=${lastFightResolution?.passedWeighIn} / disqualified=${lastFightResolution?.disqualified}`,
  );
  assertTrue("計量をパスする(階級上限以内)", lastFightResolution?.passedWeighIn === true, `${JSON.stringify(lastFightResolution)}`);
  assertTrue("失格ではない", lastFightResolution?.disqualified === false, `disqualified=${lastFightResolution?.disqualified}`);
  assertTrue("試合が成立し結果が記録される", lastFightResolution?.matchOutcome !== undefined, "matchOutcome undefined");
  assertTrue(
    "賞金が所持金に反映される(勝敗どちらでも賞金は入る)",
    state.economy.moneyYen > moneyBefore,
    `before=${moneyBefore}, after=${state.economy.moneyYen}`,
  );
  assertTrue(
    "ランキングポイントが加算される",
    (state.economy.rankingPointsBySport.mma ?? 0) > 0,
    `rankingPointsBySport.mma=${state.economy.rankingPointsBySport.mma}`,
  );
  assertTrue(
    "エントリーがクリアされる",
    state.economy.upcomingFightEntry === undefined,
    `upcomingFightEntry=${JSON.stringify(state.economy.upcomingFightEntry)}`,
  );
}

// ---------------------------------------------------------------------------
// シナリオ3: 軽度オーバー(ペナルティ圏)→ 試合は成立するが罰金+ランキング減点
// ---------------------------------------------------------------------------
function scenario3(): void {
  console.log("\n=== シナリオ3: 軽度オーバー(ペナルティ) ===");

  let state: GameState = createInitialGameState(70);
  const moneyBefore = state.economy.moneyYen;
  // featherweight上限65.8kg。14日で+1kg(70→71kg)の増量ペース＋急激カット(7%)で
  // 計量時66.03kg(上限を0.35%オーバー、2%のDQ閾値未満)になるよう仕込む
  const booking = bookFightEntry(state.economy, state.athlete.day, {
    sportId: "mma",
    weightClassId: "featherweight",
    opponentKey: "新人",
    weeksAhead: 2,
    cutPlanned: "aggressive",
    dietPaceKcalPerDay: 550, // +550kcal/日 * 14日 / 7700 = +1kg
    reHydrationHours: 20,
  });
  state = { ...state, economy: booking.economy };

  let lastFightResolution;
  for (let i = 0; i < 14; i++) {
    const result = stepGameDayWithFightCamp(state, restDay());
    state = result.state;
    if (result.fightResolution) lastFightResolution = result.fightResolution;
  }

  console.log(
    `  計量結果: weighIn=${fmt(lastFightResolution?.weighInWeightKg ?? -1)}kg / limit=${fmt(lastFightResolution?.weightLimitKg ?? -1)}kg / ` +
      `passed=${lastFightResolution?.passedWeighIn} / penaltyYen=${lastFightResolution?.penaltyYen}`,
  );
  assertTrue(
    "計量結果は体重が階級上限をわずかに超えている(65.8kg超66.1kg未満)",
    (lastFightResolution?.weighInWeightKg ?? 0) > 65.8 && (lastFightResolution?.weighInWeightKg ?? 0) < 66.1,
    `weighInWeightKg=${lastFightResolution?.weighInWeightKg}`,
  );
  assertTrue("計量はパス扱いではない(ペナルティ圏)", lastFightResolution?.passedWeighIn === false, "passedWeighIn should be false");
  assertTrue("失格ではない(試合は成立する)", lastFightResolution?.disqualified === false, "disqualified should be false");
  assertTrue("試合結果が記録される", lastFightResolution?.matchOutcome !== undefined, "matchOutcome undefined");
  assertTrue(
    "罰金(基本賞金の30%)が科される",
    lastFightResolution?.penaltyYen === 90000,
    `penaltyYen=${lastFightResolution?.penaltyYen} (expected 90000)`,
  );
  assertTrue(
    "エントリーがクリアされる",
    state.economy.upcomingFightEntry === undefined,
    `upcomingFightEntry=${JSON.stringify(state.economy.upcomingFightEntry)}`,
  );
  void moneyBefore;
}

// ---------------------------------------------------------------------------
// シナリオ4: 重度オーバー(失格)→ 試合不成立・ランキング減点のみ・エントリークリア
// ---------------------------------------------------------------------------
function scenario4(): void {
  console.log("\n=== シナリオ4: 重度オーバー(失格) ===");

  let state: GameState = createInitialGameState(70);
  // ランキング減点が見えるよう、先にmmaのランキングポイントを持たせておく
  state = { ...state, economy: { ...state.economy, rankingPointsBySport: { mma: 20 } } };
  const moneyBefore = state.economy.moneyYen;

  const booking = bookFightEntry(state.economy, state.athlete.day, {
    sportId: "mma",
    weightClassId: "flyweight", // 上限56.7kg。体重70kgのままだと23%超の大幅オーバー
    opponentKey: "新人",
    weeksAhead: 2,
    cutPlanned: "none",
    dietPaceKcalPerDay: 0,
    reHydrationHours: 20,
  });
  state = { ...state, economy: booking.economy };

  let lastFightResolution;
  for (let i = 0; i < 14; i++) {
    const result = stepGameDayWithFightCamp(state, restDay());
    state = result.state;
    if (result.fightResolution) lastFightResolution = result.fightResolution;
  }

  console.log(
    `  計量結果: weighIn=${fmt(lastFightResolution?.weighInWeightKg ?? -1)}kg / limit=${fmt(lastFightResolution?.weightLimitKg ?? -1)}kg / ` +
      `disqualified=${lastFightResolution?.disqualified}`,
  );
  assertTrue("大幅な体重オーバーで失格になる", lastFightResolution?.disqualified === true, "disqualified should be true");
  assertTrue("失格のため試合は行われない", lastFightResolution?.matchOutcome === undefined, "matchOutcome should be undefined");
  assertTrue(
    "失格のため賞金は発生しない(所持金が変化しない)",
    state.economy.moneyYen === moneyBefore,
    `before=${moneyBefore}, after=${state.economy.moneyYen}`,
  );
  assertTrue(
    "ランキングポイントが減点される",
    state.economy.rankingPointsBySport.mma === 5, // 20 - 15
    `rankingPointsBySport.mma=${state.economy.rankingPointsBySport.mma} (expected 5)`,
  );
  assertTrue(
    "エントリーがクリアされる",
    state.economy.upcomingFightEntry === undefined,
    `upcomingFightEntry=${JSON.stringify(state.economy.upcomingFightEntry)}`,
  );
}

// ---------------------------------------------------------------------------
// シナリオ5: ピーキング予測インジケーター
// ---------------------------------------------------------------------------
function scenario5(): void {
  console.log("\n=== シナリオ5: ピーキング予測インジケーター ===");

  const base = createInitialGameState(70).athlete;

  const lowFatigueAthlete = { ...base, fatigue: { cnsFatigue: 2, muscleDamage: 2, jointStress: 2 } };
  const highFatigueAthlete = { ...base, fatigue: { cnsFatigue: 20, muscleDamage: 5, jointStress: 5 } };

  const goodStatus = predictPeakingStatus(lowFatigueAthlete, 3);
  const riskStatus = predictPeakingStatus(highFatigueAthlete, 5);
  const watchStatus = predictPeakingStatus(highFatigueAthlete, 20);

  console.log(`  低疲労×残り3日 → ${goodStatus} / 高疲労×残り5日 → ${riskStatus} / 高疲労×残り20日 → ${watchStatus}`);
  assertTrue("疲労が低い場合は'good'", goodStatus === "good", `actual=${goodStatus}`);
  assertTrue("疲労が高く残り日数が少ない場合は'risk'", riskStatus === "risk", `actual=${riskStatus}`);
  assertTrue("疲労が高いが残り日数に余裕がある場合は'watch'", watchStatus === "watch", `actual=${watchStatus}`);
}

scenario1();
scenario2();
scenario3();
scenario4();
scenario5();

console.log("\n=================================================");
if (failureCount === 0) {
  console.log("TOTAL RESULT: ALL PASS (0 failures)");
  process.exit(0);
} else {
  console.log(`TOTAL RESULT: ${failureCount} FAILURE(S)`);
  process.exit(1);
}
