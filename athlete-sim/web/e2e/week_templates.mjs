// PDCA#6 結合テスト: 週間メニューの「繰り返し適用」と「テンプレート保存/読み込み」を検証する。
// (a) 同じメニューをN週間繰り返し適用した結果が、同じメニューをN回手動で適用した結果と一致する。
// (b) 保存したテンプレートを読み込むと、保存時の内容が正確に復元される。
//
// 実行: node e2e/week_templates.mjs (事前に `npm run build` 済みであること。`npm run e2e` で実行)
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { setTimeout as sleep } from "node:timers/promises";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const PORT = 4175;
const EXTERNAL_BASE_URL = process.env.E2E_BASE_URL;
const BASE_URL = EXTERNAL_BASE_URL ?? `http://localhost:${PORT}/`;
const GAMESTATE_KEY = "athlete-sim:gamestate:v1";

let failures = 0;
function assertTrue(label, condition, detail) {
  const status = condition ? "PASS" : "FAIL";
  if (!condition) failures++;
  console.log(`[${status}] ${label}${detail ? " — " + detail : ""}`);
}

function startPreviewServer() {
  return spawn("npx", ["vite", "preview", "--port", String(PORT), "--strictPort"], {
    cwd: new URL("..", import.meta.url).pathname,
    stdio: ["ignore", "pipe", "pipe"],
  });
}

async function waitForServer(url, timeoutMs = 15000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(url);
      if (res.ok) return;
    } catch {
      // not ready yet
    }
    await sleep(250);
  }
  throw new Error(`server did not become ready within ${timeoutMs}ms`);
}

async function freshStart(page) {
  await page.goto(BASE_URL, { waitUntil: "networkidle" });
  await page.evaluate(() => localStorage.clear());
  await page.reload({ waitUntil: "networkidle" });
}

async function readGameState(page) {
  const raw = await page.evaluate((key) => localStorage.getItem(key), GAMESTATE_KEY);
  return JSON.parse(raw).state;
}

/** 月曜を「トレーニング」にしてデフォルト種目(ベンチプレス)を1つ追加する */
async function setMondayTraining(page) {
  await page.getByRole("button", { name: "週間編成" }).click();
  const monday = page.locator(".day-card").nth(0);
  await monday.getByRole("button", { name: "トレーニング", exact: true }).click();
  await monday.getByRole("button", { name: "+ 種目を追加" }).click();
}

async function run() {
  const server = EXTERNAL_BASE_URL ? null : startPreviewServer();
  try {
    await waitForServer(BASE_URL);

    const browser = await chromium.launch({
      executablePath: "/opt/pw-browsers/chromium",
      headless: true,
      args: ["--no-sandbox"],
    });
    const consoleErrors = [];
    try {
      // ---- (a) 繰り返し適用 vs 手動N回適用 の結果一致 ----
      console.log("\n=== (a) 繰り返し適用 vs 手動N回適用 ===");

      const pageRepeat = await browser.newPage();
      pageRepeat.on("console", (msg) => {
        if (msg.type() === "error") consoleErrors.push(msg.text());
      });
      pageRepeat.on("pageerror", (err) => consoleErrors.push(`pageerror: ${err.message}`));

      await freshStart(pageRepeat);
      await setMondayTraining(pageRepeat);
      const repeatSlider = pageRepeat.locator('input[type="range"]').last();
      await repeatSlider.fill("3");
      await pageRepeat.getByRole("button", { name: /この構成で3週間進める/ }).click();
      await pageRepeat.waitForSelector("text=ホーム");
      const repeatState = await readGameState(pageRepeat);

      const pageManual = await browser.newPage();
      await freshStart(pageManual);
      for (let i = 0; i < 3; i++) {
        await setMondayTraining(pageManual);
        await pageManual.getByRole("button", { name: "この週を進める" }).click();
        await pageManual.waitForSelector("text=ホーム");
      }
      const manualState = await readGameState(pageManual);

      assertTrue(
        "繰り返し適用後のDayが、手動3回適用後のDayと一致する",
        repeatState.athlete.day === manualState.athlete.day,
        `repeat=${repeatState.athlete.day}, manual=${manualState.athlete.day}`,
      );
      assertTrue(
        "繰り返し適用後の最大筋力が、手動3回適用後と完全に一致する",
        repeatState.athlete.fitness.maxStrength === manualState.athlete.fitness.maxStrength,
        `repeat=${repeatState.athlete.fitness.maxStrength}, manual=${manualState.athlete.fitness.maxStrength}`,
      );
      assertTrue(
        "繰り返し適用後の所持金が、手動3回適用後と一致する",
        repeatState.economy.moneyYen === manualState.economy.moneyYen,
        `repeat=${repeatState.economy.moneyYen}, manual=${manualState.economy.moneyYen}`,
      );
      assertTrue(
        "繰り返し適用後のCNS疲労が、手動3回適用後と完全に一致する",
        repeatState.athlete.fatigue.cnsFatigue === manualState.athlete.fatigue.cnsFatigue,
        `repeat=${repeatState.athlete.fatigue.cnsFatigue}, manual=${manualState.athlete.fatigue.cnsFatigue}`,
      );

      await pageRepeat.close();
      await pageManual.close();

      // ---- (b) テンプレート保存/読み込み ----
      console.log("\n=== (b) テンプレート保存/読み込み ===");
      const page = await browser.newPage();
      page.on("console", (msg) => {
        if (msg.type() === "error") consoleErrors.push(msg.text());
      });
      page.on("pageerror", (err) => consoleErrors.push(`pageerror: ${err.message}`));

      await freshStart(page);
      await setMondayTraining(page);
      const sleepSlider = page.locator('.panel input[type="range"]').first();
      await sleepSlider.fill("0.9");
      await page.locator('input[type="text"][placeholder="テンプレート名"]').fill("プッシュ週");
      await page.getByRole("button", { name: "現在の週を保存" }).click();
      const savedMessage = await page.locator(".muted.small").first().textContent();
      assertTrue("保存後に確認メッセージが表示される", (savedMessage ?? "").includes("保存しました"), `message=${savedMessage}`);

      // ページをリロードしてもテンプレート(localStorage)が残ることを確認
      await page.reload({ waitUntil: "networkidle" });
      await page.getByRole("button", { name: "週間編成" }).click();

      // 保存前に別の構成(全日休養)に戻ってから読み込み、復元されるか確認
      const templateSelect = page.locator("select", { hasText: "テンプレートを選択" });
      await templateSelect.selectOption({ label: "プッシュ週" });
      await page.getByRole("button", { name: "読み込む" }).click();

      const loadedMessage = await page.locator(".muted.small").first().textContent();
      assertTrue("読み込み後に確認メッセージが表示される", (loadedMessage ?? "").includes("読み込みました"), `message=${loadedMessage}`);

      const mondayAfterLoad = page.locator(".day-card").nth(0);
      const trainingActive = await mondayAfterLoad
        .getByRole("button", { name: "トレーニング", exact: true })
        .evaluate((el) => el.classList.contains("segmented__active"));
      assertTrue("読み込み後、月曜が「トレーニング」として復元される", trainingActive, `trainingActive=${trainingActive}`);
      const slotCount = await mondayAfterLoad.locator(".slot-row").count();
      assertTrue("読み込み後、保存していた種目スロットが復元される", slotCount === 1, `slotCount=${slotCount}`);

      const restoredSleepValue = await page.locator('.panel input[type="range"]').first().inputValue();
      assertTrue(
        "読み込み後、保存していた睡眠品質が復元される",
        Math.abs(Number(restoredSleepValue) - 0.9) < 1e-6,
        `restoredSleepValue=${restoredSleepValue}`,
      );

      // ---- (c) 「月曜の内容を全曜日にコピー」で他の曜日にも同じ構成が反映される ----
      console.log("\n=== (c) 月曜の内容を全曜日にコピー ===");
      await page.getByRole("button", { name: "月曜の内容を全曜日にコピー" }).click();
      const tuesday = page.locator(".day-card").nth(1);
      const tuesdayTrainingActive = await tuesday
        .getByRole("button", { name: "トレーニング", exact: true })
        .evaluate((el) => el.classList.contains("segmented__active"));
      assertTrue("コピー後、火曜も「トレーニング」になる", tuesdayTrainingActive, `tuesdayTrainingActive=${tuesdayTrainingActive}`);
      const tuesdaySlotCount = await tuesday.locator(".slot-row").count();
      assertTrue("コピー後、火曜にも種目スロットが1つ反映される", tuesdaySlotCount === 1, `tuesdaySlotCount=${tuesdaySlotCount}`);

      assertTrue("ブラウザのconsole/pageエラーが発生していない", consoleErrors.length === 0, JSON.stringify(consoleErrors));
      await page.close();
    } finally {
      await browser.close();
    }
  } finally {
    if (server) server.kill();
  }

  console.log("\n=================================================");
  if (failures === 0) {
    console.log("TOTAL RESULT: ALL PASS (0 failures)");
    process.exit(0);
  } else {
    console.log(`TOTAL RESULT: ${failures} FAILURE(S)`);
    process.exit(1);
  }
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
