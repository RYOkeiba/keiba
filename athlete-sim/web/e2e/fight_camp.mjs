// PDCA#5 結合テスト: 試合エントリー(ファイトキャンプ)のUI操作を実際に行い、
// (a) 計量パス＋試合成立パターン と (b) 水抜き過多/計量失敗(失格)パターン の両方を確認する。
//
// 実行: node e2e/fight_camp.mjs (事前に `npm run build` 済みであること。`npm run e2e` で両方実行)
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { setTimeout as sleep } from "node:timers/promises";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const PORT = 4174;
const EXTERNAL_BASE_URL = process.env.E2E_BASE_URL;
const BASE_URL = EXTERNAL_BASE_URL ?? `http://localhost:${PORT}/`;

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

async function bookEntry(page, { sportId, weightClassId, weeksAhead }) {
  await page.getByRole("button", { name: "試合", exact: true }).click();
  const form = page.locator(".fight-camp").first();
  await form.locator("select").nth(0).selectOption(sportId);
  await form.locator("select").nth(1).selectOption(weightClassId);
  // 週数スライダーをweeksAheadに設定(range input, keyboardで調整)
  const weeksSlider = form.locator('input[type="range"]').nth(0);
  await weeksSlider.fill(String(weeksAhead));
  await form.getByRole("button", { name: "エントリーする" }).click();
}

/** 週間編成タブで、全日「休養」のまま指定週数分「この週を進める」を押す */
async function advanceRestWeeks(page, weeks) {
  for (let w = 0; w < weeks; w++) {
    await page.getByRole("button", { name: "週間編成" }).click();
    await page.getByRole("button", { name: "この週を進める" }).click();
    await page.waitForSelector("text=ホーム");
  }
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
      const page = await browser.newPage();
      page.on("console", (msg) => {
        if (msg.type() === "error") consoleErrors.push(msg.text());
      });
      page.on("pageerror", (err) => consoleErrors.push(`pageerror: ${err.message}`));

      // ---- パターンA: 計量パス＋試合成立(MMAライト級、上限70.3kg、体重70kgのままパス) ----
      console.log("\n=== パターンA: 計量パス＋試合成立 ===");
      await freshStart(page);
      const moneyBeforeA = await page.locator(".stat-chip__value").nth(1).textContent();

      await bookEntry(page, { sportId: "mma", weightClassId: "lightweight", weeksAhead: 2 });
      const countdownVisible = await page.locator(".fight-camp", { hasText: "ファイトキャンプ進行中" }).isVisible();
      assertTrue("エントリー後、ファイトキャンプのカウントダウン表示に切り替わる", countdownVisible, `visible=${countdownVisible}`);

      await advanceRestWeeks(page, 2); // 14日進める(ちょうど試合日)

      const weekLogTextA = await page.locator(".panel", { hasText: "直近の週の結果" }).textContent();
      assertTrue(
        "計量パスのログが表示される",
        (weekLogTextA ?? "").includes("計量パス"),
        `weekLog includes '計量パス': ${(weekLogTextA ?? "").includes("計量パス")}`,
      );
      assertTrue(
        "失格のログは表示されない(パターンAでは失格しない)",
        !(weekLogTextA ?? "").includes("計量失格"),
        `weekLog: ${weekLogTextA}`,
      );

      const moneyAfterA = await page.locator(".stat-chip__value").nth(1).textContent();
      const toYen = (s) => Number((s ?? "").replace(/[^0-9.-]/g, ""));
      assertTrue(
        "試合成立により賞金が所持金に反映される",
        toYen(moneyAfterA) > toYen(moneyBeforeA),
        `before=${moneyBeforeA} after=${moneyAfterA}`,
      );

      await page.getByRole("button", { name: "試合", exact: true }).click();
      const entryFormVisibleAfterA = await page.locator(".fight-camp", { hasText: "試合にエントリーする" }).isVisible();
      assertTrue(
        "試合成立後、エントリーがクリアされ再度エントリーフォームが表示される",
        entryFormVisibleAfterA,
        `visible=${entryFormVisibleAfterA}`,
      );

      // ---- パターンB: 水抜き過多/計量失敗(失格、MMAフライ級、上限56.7kg、体重70kgでは大幅オーバー) ----
      console.log("\n=== パターンB: 水抜き過多/計量失敗(失格) ===");
      await freshStart(page);
      const moneyBeforeB = await page.locator(".stat-chip__value").nth(1).textContent();

      await bookEntry(page, { sportId: "mma", weightClassId: "flyweight", weeksAhead: 2 });
      await advanceRestWeeks(page, 2);

      const weekLogTextB = await page.locator(".panel", { hasText: "直近の週の結果" }).textContent();
      assertTrue(
        "計量失格のログが表示される",
        (weekLogTextB ?? "").includes("計量失格"),
        `weekLog: ${weekLogTextB}`,
      );
      assertTrue(
        "計量パスのログは表示されない(パターンBでは失格する)",
        !(weekLogTextB ?? "").includes("計量パス"),
        `weekLog: ${weekLogTextB}`,
      );

      const moneyAfterB = await page.locator(".stat-chip__value").nth(1).textContent();
      assertTrue(
        "失格のため試合は行われず所持金は変化しない",
        toYen(moneyAfterB) === toYen(moneyBeforeB),
        `before=${moneyBeforeB} after=${moneyAfterB}`,
      );

      await page.getByRole("button", { name: "試合", exact: true }).click();
      const entryFormVisibleAfterB = await page.locator(".fight-camp", { hasText: "試合にエントリーする" }).isVisible();
      assertTrue(
        "失格後もエントリーがクリアされ再度エントリーフォームが表示される",
        entryFormVisibleAfterB,
        `visible=${entryFormVisibleAfterB}`,
      );

      assertTrue("ブラウザのconsole/pageエラーが発生していない", consoleErrors.length === 0, JSON.stringify(consoleErrors));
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
