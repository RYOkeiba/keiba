/**
 * PDCA#1 科学的妥当性の自動検証スクリプト。
 * ここでの数値がこのエンジンの挙動の「正」であり、HANDOVER.md/PDCA_LOG.mdの
 * 合格基準に対してPASS/FAILを機械的に判定する。Claudeの暗算では判断しない。
 *
 * 実行: npm run verify (内部で tsc → node dist/verify/run_verification.js)
 */
import { createInitialAthlete, computeForm } from "../src/adaptation.js";
import { simulate } from "../src/simulate.js";
import { applyWaterCut, competitionDayPerformance } from "../src/weightCut.js";
import type { AthleteState, DayInput, SessionItem } from "../src/types.js";

let failureCount = 0;

function assertTrue(label: string, condition: boolean, detail: string): void {
  const status = condition ? "PASS" : "FAIL";
  if (!condition) failureCount++;
  console.log(`[${status}] ${label} — ${detail}`);
}

function restDay(sleepQuality = 0.7, carbIntakeGrams = 250): DayInput {
  return { sessions: [], sleepQuality, carbIntakeGrams };
}

function trainingDay(sessions: SessionItem[], sleepQuality = 0.7, carbIntakeGrams = 300): DayInput {
  return { sessions, sleepQuality, carbIntakeGrams };
}

function fmt(n: number): string {
  return n.toFixed(2);
}

// ---------------------------------------------------------------------------
// シナリオ1: 適正ボリューム＋ディロードでピーキング（超回復）が起きること
// ---------------------------------------------------------------------------
function scenario1(): void {
  console.log("\n=== シナリオ1: 適正ボリューム＋ディロードによるピーキング ===");
  let athlete: AthleteState = createInitialAthlete(75);
  const days: DayInput[] = [];

  // Phase A: 3週間、週3回のBIG3(standard, 4セット)＋週4回のレスト
  for (let week = 0; week < 3; week++) {
    days.push(
      trainingDay([
        { exerciseId: "low_bar_squat", mode: "standard", sets: 4 },
        { exerciseId: "bench_press", mode: "standard", sets: 4 },
      ]),
      restDay(),
      trainingDay([
        { exerciseId: "conventional_deadlift", mode: "standard", sets: 4 },
        { exerciseId: "military_press", mode: "standard", sets: 4 },
      ]),
      restDay(),
      trainingDay([
        { exerciseId: "low_bar_squat", mode: "standard", sets: 4 },
        { exerciseId: "weighted_pullup", mode: "standard", sets: 4 },
      ]),
      restDay(),
      restDay(),
    );
  }
  const loadingPhaseDays = days.length;

  // Phase B: 1週間のディロード（頻度・セット数を大きく落としつつ最低限の刺激は維持し、
  // 睡眠・糖質を手厚くして回復を優先する。完全休養ではなく、フィットネスの維持＋疲労の解消を狙う）
  for (let i = 0; i < 7; i++) {
    if (i % 2 === 0) {
      const exerciseId = i % 4 === 0 ? "low_bar_squat" : "bench_press";
      days.push(trainingDay([{ exerciseId, mode: "conservative", sets: 2 }], 0.85, 280));
    } else {
      days.push(restDay(0.85, 280));
    }
  }

  const { log } = simulate(athlete, days);

  const loadingPhaseForms = log.slice(0, loadingPhaseDays).map((d) => d.form);
  const deloadPhaseForms = log.slice(loadingPhaseDays).map((d) => d.form);

  const maxFormLoading = Math.max(...loadingPhaseForms);
  const formAtEndOfLoading = loadingPhaseForms[loadingPhaseForms.length - 1];
  const maxFormDeload = Math.max(...deloadPhaseForms);
  const formAtEndOfDeload = deloadPhaseForms[deloadPhaseForms.length - 1];

  console.log(
    `  loading終値Form=${fmt(formAtEndOfLoading)} / loading中最大Form=${fmt(maxFormLoading)} / ` +
      `deload中最大Form=${fmt(maxFormDeload)} / deload終値Form=${fmt(formAtEndOfDeload)}`,
  );

  assertTrue(
    "deload中にForm(フィットネス-疲労)がloading期間中の最大値を上回る(ピーキング発生)",
    maxFormDeload > maxFormLoading,
    `maxFormDeload=${fmt(maxFormDeload)} > maxFormLoading=${fmt(maxFormLoading)}`,
  );
  assertTrue(
    "deload終了時点のFormがloading終了時点より高い",
    formAtEndOfDeload > formAtEndOfLoading,
    `formAtEndOfDeload=${fmt(formAtEndOfDeload)} > formAtEndOfLoading=${fmt(formAtEndOfLoading)}`,
  );
}

// ---------------------------------------------------------------------------
// シナリオ2: 限界突破連打でCNS破綻・怪我が発生すること（堅実運用では発生しない）
// ---------------------------------------------------------------------------
function scenario2(): void {
  console.log("\n=== シナリオ2: 限界突破連打によるCNS破綻・怪我の発生 ===");

  const overreachDays: DayInput[] = [];
  for (let i = 0; i < 14; i++) {
    const exerciseId = i % 2 === 0 ? "conventional_deadlift" : "low_bar_squat";
    overreachDays.push(
      trainingDay([{ exerciseId, mode: "overreach", sets: 6 }], 0.5, 220),
    );
  }
  const overreachAthlete = createInitialAthlete(75);
  const { finalAthlete: overreachFinal, log: overreachLog } = simulate(overreachAthlete, overreachDays);
  const overreachInjuryDays = overreachLog.filter((d) => d.injuryTriggeredToday).length;

  const conservativeDays: DayInput[] = [];
  for (let i = 0; i < 14; i++) {
    const exerciseId = i % 2 === 0 ? "conventional_deadlift" : "low_bar_squat";
    conservativeDays.push(
      trainingDay([{ exerciseId, mode: "conservative", sets: 6 }], 0.7, 280),
    );
  }
  const conservativeAthlete = createInitialAthlete(75);
  const { log: conservativeLog } = simulate(conservativeAthlete, conservativeDays);
  const conservativeInjuryDays = conservativeLog.filter((d) => d.injuryTriggeredToday).length;

  console.log(
    `  overreach連打: 怪我発生日数=${overreachInjuryDays}/14, 累積injuryEvents=${overreachFinal.injuryEvents.length}, ` +
      `最終CNS疲労=${fmt(overreachFinal.fatigue.cnsFatigue)}`,
  );
  console.log(`  堅実連打(同頻度・同セット数): 怪我発生日数=${conservativeInjuryDays}/14`);

  assertTrue(
    "休養なしの限界突破連打で怪我(CNS疲労/関節ストレス閾値超え)が発生する",
    overreachInjuryDays > 0 && overreachFinal.injuryEvents.length > 0,
    `overreachInjuryDays=${overreachInjuryDays}, injuryEvents=${overreachFinal.injuryEvents.length}`,
  );
  assertTrue(
    "同じ頻度・セット数でも堅実モードでは怪我が発生しない",
    conservativeInjuryDays === 0,
    `conservativeInjuryDays=${conservativeInjuryDays}`,
  );
}

// ---------------------------------------------------------------------------
// シナリオ3: 有酸素過多で筋肥大が鈍化すること（干渉効果）
// ---------------------------------------------------------------------------
function scenario3(): void {
  console.log("\n=== シナリオ3: 有酸素過多による筋肥大の鈍化（干渉効果） ===");

  function buildResistanceOnlyDays(): DayInput[] {
    const days: DayInput[] = [];
    for (let week = 0; week < 3; week++) {
      days.push(
        trainingDay([
          { exerciseId: "low_bar_squat", mode: "standard", sets: 4 },
          { exerciseId: "bench_press", mode: "standard", sets: 4 },
        ]),
        restDay(),
        trainingDay([
          { exerciseId: "conventional_deadlift", mode: "standard", sets: 4 },
          { exerciseId: "weighted_pullup", mode: "standard", sets: 4 },
        ]),
        restDay(),
        restDay(),
        restDay(),
        restDay(),
      );
    }
    return days;
  }

  const controlAthlete = createInitialAthlete(75);
  const controlDays = buildResistanceOnlyDays();
  const { finalAthlete: controlFinal } = simulate(controlAthlete, controlDays);

  const aerobicOverloadAthlete = createInitialAthlete(75);
  const aerobicOverloadDays = buildResistanceOnlyDays().map((day) => ({
    ...day,
    sessions: [...day.sessions, { exerciseId: "vo2max_interval", mode: "standard" as const, minutes: 35 }],
  }));
  const { finalAthlete: aerobicFinal } = simulate(aerobicOverloadAthlete, aerobicOverloadDays);

  const hypertrophyControl = controlFinal.fitness.hypertrophy;
  const hypertrophyAerobicOverload = aerobicFinal.fitness.hypertrophy;
  const reductionPct = (1 - hypertrophyAerobicOverload / hypertrophyControl) * 100;

  console.log(
    `  筋肥大(対照/レジスタンスのみ)=${fmt(hypertrophyControl)} / ` +
      `筋肥大(有酸素過多併用)=${fmt(hypertrophyAerobicOverload)} / 低下率=${fmt(reductionPct)}%`,
  );

  assertTrue(
    "同一のレジスタンス負荷に対し、有酸素過多条件の筋肥大フィットネスが対照より明確に低い(5%以上の低下)",
    hypertrophyAerobicOverload < hypertrophyControl && reductionPct >= 5,
    `reductionPct=${fmt(reductionPct)}%`,
  );
}

// ---------------------------------------------------------------------------
// シナリオ4: 水抜き減量で試合当日パフォーマンスが落ちること
// ---------------------------------------------------------------------------
function scenario4(): void {
  console.log("\n=== シナリオ4: 水抜き減量による試合当日パフォーマンス低下 ===");

  const bodyWeightKg = 70;
  const reHydrationHours = 20; // 計量〜試合開始までの一般的な時間

  const none = applyWaterCut(bodyWeightKg, "none");
  const moderate = applyWaterCut(bodyWeightKg, "moderate");
  const aggressive = applyWaterCut(bodyWeightKg, "aggressive");

  const perfNone = competitionDayPerformance(none.hydrationPctAtWeighIn, reHydrationHours);
  const perfModerate = competitionDayPerformance(moderate.hydrationPctAtWeighIn, reHydrationHours);
  const perfAggressive = competitionDayPerformance(aggressive.hydrationPctAtWeighIn, reHydrationHours);

  console.log(
    `  なし: 計量体重=${fmt(none.weighInWeightKg)}kg compositeScore=${fmt(perfNone.compositeScore)} ` +
      `(stamina=${fmt(perfNone.stamina)}, durability=${fmt(perfNone.strikeDurability)}, cns=${fmt(perfNone.cnsOutput)})`,
  );
  console.log(
    `  中程度: 計量体重=${fmt(moderate.weighInWeightKg)}kg compositeScore=${fmt(perfModerate.compositeScore)} ` +
      `(stamina=${fmt(perfModerate.stamina)}, durability=${fmt(perfModerate.strikeDurability)}, cns=${fmt(perfModerate.cnsOutput)})`,
  );
  console.log(
    `  急激: 計量体重=${fmt(aggressive.weighInWeightKg)}kg compositeScore=${fmt(perfAggressive.compositeScore)} ` +
      `(stamina=${fmt(perfAggressive.stamina)}, durability=${fmt(perfAggressive.strikeDurability)}, cns=${fmt(perfAggressive.cnsOutput)})`,
  );

  assertTrue(
    "急激な水抜きは計量上は体重を落とせる(階級変更が成立する)",
    aggressive.weighInWeightKg < moderate.weighInWeightKg && moderate.weighInWeightKg < none.weighInWeightKg,
    `aggressive=${fmt(aggressive.weighInWeightKg)}kg < moderate=${fmt(moderate.weighInWeightKg)}kg < none=${fmt(none.weighInWeightKg)}kg`,
  );
  assertTrue(
    "急激な水抜きは、水抜きなしに比べて試合当日の複合パフォーマンス(スタミナ/打撃耐性/CNS出力)が明確に低い",
    perfAggressive.compositeScore < perfNone.compositeScore - 0.1,
    `perfAggressive=${fmt(perfAggressive.compositeScore)} vs perfNone=${fmt(perfNone.compositeScore)}`,
  );
  assertTrue(
    "水抜き強度が単調であるほど(なし<中程度<急激)試合当日パフォーマンスが単調に低下する",
    perfNone.compositeScore > perfModerate.compositeScore && perfModerate.compositeScore > perfAggressive.compositeScore,
    `none=${fmt(perfNone.compositeScore)} > moderate=${fmt(perfModerate.compositeScore)} > aggressive=${fmt(perfAggressive.compositeScore)}`,
  );
}

scenario1();
scenario2();
scenario3();
scenario4();

console.log("\n=================================================");
if (failureCount === 0) {
  console.log("TOTAL RESULT: ALL PASS (0 failures)");
  process.exit(0);
} else {
  console.log(`TOTAL RESULT: ${failureCount} FAILURE(S)`);
  process.exit(1);
}
