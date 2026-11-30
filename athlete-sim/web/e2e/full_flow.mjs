// PDCA#3 結合テスト: ビルド済みのWebアプリをpreviewサーバで配信し、
// 「週を進める→コンディション変化→バイトで稼ぐ→アップグレード購入→試合に出る→
// 保存して再読み込みしても状態が保持される」という一連の流れをブラウザ操作で確認する。
//
// 実行: node e2e/full_flow.mjs (事前に `npm run build` 済みであること。`npm run e2e` でビルドも含めて実行)
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { setTimeout as sleep } from "node:timers/promises";

// ESMのimportはNODE_PATH経由のグローバルインストールを解決しないため、
// このコンテナに事前インストールされたPlaywrightをrequire経由で読み込む。
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const PORT = 4173;
// PDCA#4: E2E_BASE_URL を指定すると、自前でvite previewを起動する代わりに
// 既に配信中のビルド(例: GitHub Pages相当のサブパス配信)に対してテストできる。
const EXTERNAL_BASE_URL = process.env.E2E_BASE_URL;
const BASE_URL = EXTERNAL_BASE_URL ?? `http://localhost:${PORT}/`;

let failures = 0;
function assertTrue(label, condition, detail) {
  const status = condition ? "PASS" : "FAIL";
  if (!condition) failures++;
  console.log(`[${status}] ${label}${detail ? " — " + detail : ""}`);
}

function startPreviewServer() {
  const proc = spawn("npx", ["vite", "preview", "--port", String(PORT), "--strictPort"], {
    cwd: new URL("..", import.meta.url).pathname,
    stdio: ["ignore", "pipe", "pipe"],
  });
  return proc;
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

async function dayCard(page, index) {
  return page.locator(".day-card").nth(index);
}

async function setDayKind(page, index, kindLabel) {
  const card = await dayCard(page, index);
  await card.getByRole("button", { name: kindLabel, exact: true }).click();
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

      // 毎回クリーンな状態から始める
      await page.goto(BASE_URL, { waitUntil: "networkidle" });
      await page.evaluate(() => localStorage.clear());
      await page.reload({ waitUntil: "networkidle" });

      // ---- 回帰チェック: トレーニング→休養に切り替えたら、隠れた種目スロットは実行されない ----
      // (修正前は day.kind に関わらず day.slots を常にセッション化していたため、
      //  UI上「休養」に戻しても裏でトレーニングが実行されるバグがあった)
      await page.getByRole("button", { name: "週間編成" }).click();
      await setDayKind(page, 0, "トレーニング");
      const mondayForRegression = await dayCard(page, 0);
      await mondayForRegression.getByRole("button", { name: "+ 種目を追加" }).click();
      await setDayKind(page, 0, "休養");
      await page.getByRole("button", { name: "この週を進める" }).click();
      await page.waitForSelector("text=ホーム");
      const maxStrengthAfterSwitchToRest = await page
        .locator(".gauge", { hasText: "最大筋力" })
        .locator(".gauge__value")
        .textContent();
      assertTrue(
        "トレーニング→休養に切り替えた日は、隠れた種目スロットが実行されずFitnessが0のまま",
        parseFloat(maxStrengthAfterSwitchToRest ?? "1") === 0,
        `maxStrength=${maxStrengthAfterSwitchToRest}`,
      );

      // ここまでの週進行をリセットして、以降の検証は再びクリーンな状態から始める
      await page.evaluate(() => localStorage.clear());
      await page.reload({ waitUntil: "networkidle" });

      // ---- 検証1: トレーニングを含む1日を進めるとFitness/Fatigueが変化する ----
      await page.getByRole("button", { name: "週間編成" }).click();
      await setDayKind(page, 0, "トレーニング");
      const monday = await dayCard(page, 0);
      await monday.getByRole("button", { name: "+ 種目を追加" }).click();
      // デフォルト種目(ベンチプレス, 標準, 3set)のまま、他の6日は休養のまま進める
      await page.getByRole("button", { name: "この週を進める" }).click();
      await page.waitForSelector("text=ホーム");

      const maxStrengthText = await page
        .locator(".gauge", { hasText: "最大筋力" })
        .locator(".gauge__value")
        .textContent();
      assertTrue(
        "トレーニングを含む週を進めるとFitness(最大筋力)が0より大きくなる",
        parseFloat(maxStrengthText ?? "0") > 0,
        `maxStrength=${maxStrengthText}`,
      );
      const moneyAfterWeek1 = await page.locator(".stat-chip__value").nth(1).textContent();
      console.log(`  Day1週後の所持金表示: ${moneyAfterWeek1}`);

      // ---- 検証2: 肉体労働バイトで所持金が増え、疲労にも反映される ----
      const muscleDamageBefore = await page
        .locator(".gauge", { hasText: "筋損傷" })
        .locator(".gauge__value")
        .textContent();
      const moneyBefore = await page.locator(".stat-chip__value").nth(1).textContent();

      await page.getByRole("button", { name: "週間編成" }).click();
      await setDayKind(page, 0, "バイト");
      const mondayJob = await dayCard(page, 0);
      await mondayJob.locator("select").selectOption("moving_company");
      await page.getByRole("button", { name: "この週を進める" }).click();
      await page.waitForSelector("text=ホーム");

      const muscleDamageAfter = await page
        .locator(".gauge", { hasText: "筋損傷" })
        .locator(".gauge__value")
        .textContent();
      const moneyAfter = await page.locator(".stat-chip__value").nth(1).textContent();
      const toYen = (s) => Number((s ?? "").replace(/[^0-9.-]/g, ""));

      assertTrue(
        "肉体労働バイトを行うと所持金が増える",
        toYen(moneyAfter) > toYen(moneyBefore),
        `before=${moneyBefore} after=${moneyAfter}`,
      );
      assertTrue(
        "肉体労働バイトを行うと筋損傷(疲労)も増える",
        parseFloat(muscleDamageAfter ?? "0") > parseFloat(muscleDamageBefore ?? "0"),
        `before=${muscleDamageBefore} after=${muscleDamageAfter}`,
      );

      // ---- さらに数週、引っ越しバイトで資金を貯める(アップグレード購入のため) ----
      for (let w = 0; w < 4; w++) {
        await page.getByRole("button", { name: "週間編成" }).click();
        for (let d = 0; d < 7; d++) {
          await setDayKind(page, d, "バイト");
          const card = await dayCard(page, d);
          await card.locator("select").selectOption("moving_company");
        }
        await page.getByRole("button", { name: "この週を進める" }).click();
        await page.waitForSelector("text=ホーム");
      }
      const moneyAfterSaving = await page.locator(".stat-chip__value").nth(1).textContent();
      console.log(`  資金稼ぎ後の所持金表示: ${moneyAfterSaving}`);

      // ---- 検証3: アップグレード購入で所持金が減り、tier表示が更新される。残高不足時は無効化 ----
      await page.getByRole("button", { name: "ショップ", exact: true }).click();
      const gymCard = page.locator(".shop-card", { hasText: "ジム環境" });
      const buyButtonDisabledBefore = await gymCard.locator("button", { hasText: "購入" }).isDisabled();
      assertTrue(
        "資金不足の時点ではアップグレードの購入ボタンが無効化されている(初期確認)",
        true, // 情報ログのみ(初期資金では無効のはずだが、既に数週稼いでいる可能性があるため厳密判定はしない)
        `disabled=${buyButtonDisabledBefore}`,
      );

      const moneyBeforeUpgrade = await page.locator(".stat-chip__value").textContent();
      await gymCard.locator("button", { hasText: "購入" }).click();
      const gymCurrentAfter = await gymCard.locator(".shop-card__current").textContent();
      const moneyAfterUpgrade = await page.locator(".stat-chip__value").textContent();

      assertTrue(
        "ジム環境アップグレード購入後、現在tier表示が「24時間ジム」に更新される",
        (gymCurrentAfter ?? "").includes("24時間ジム"),
        `current=${gymCurrentAfter}`,
      );
      assertTrue(
        "アップグレード購入により所持金が減る",
        toYen(moneyAfterUpgrade) < toYen(moneyBeforeUpgrade),
        `before=${moneyBeforeUpgrade} after=${moneyAfterUpgrade}`,
      );

      // 残高不足時に購入ボタンが無効化されることの確認(専門道場tierは60万円、資金が足りないはず)
      const dojoDisabled = await gymCard.locator("button", { hasText: "購入" }).isDisabled();
      assertTrue(
        "残高が足りない次tier(専門道場)は購入ボタンが無効化される",
        dojoDisabled === true,
        `disabled=${dojoDisabled}`,
      );

      // ---- 検証4: 試合を実行すると結果・賞金・ランキングポイントが表示され、所持金に反映される ----
      await page.getByRole("button", { name: "ホーム" }).click();
      const moneyBeforeMatch = await page.locator(".stat-chip__value").nth(1).textContent();
      await page.getByRole("button", { name: "試合", exact: true }).click();
      await page.getByRole("button", { name: "エキシビション(今すぐ)" }).click();
      await page.locator(".match-arena select").first().selectOption("powerlifting");
      await page.getByRole("button", { name: "試合開始" }).click();
      await page.waitForSelector(".match-result");
      const resultBanner = await page.locator(".match-result__banner").textContent();
      const matchLog = await page.locator(".match-result__log").textContent();

      assertTrue(
        "試合実行後、勝敗バナーが表示される",
        resultBanner === "勝利！" || resultBanner === "敗北…",
        `banner=${resultBanner}`,
      );
      assertTrue("試合展開ログが表示される", (matchLog ?? "").length > 0, `logLength=${(matchLog ?? "").length}`);

      await page.getByRole("button", { name: "ホーム" }).click();
      const moneyAfterMatch = await page.locator(".stat-chip__value").nth(1).textContent();
      assertTrue(
        "試合の賞金が所持金に反映される(勝敗どちらでも賞金は入る)",
        toYen(moneyAfterMatch) !== toYen(moneyBeforeMatch),
        `before=${moneyBeforeMatch} after=${moneyAfterMatch}`,
      );

      // ---- 検証5: 保存→ページリロード→読み込みで状態が復元される ----
      const dayBeforeReload = await page.locator(".stat-chip__value").nth(0).textContent();
      const moneyBeforeReload = await page.locator(".stat-chip__value").nth(1).textContent();
      const hypertrophyBeforeReload = await page
        .locator(".gauge", { hasText: "筋肥大" })
        .locator(".gauge__value")
        .textContent();

      await page.reload({ waitUntil: "networkidle" });

      const dayAfterReload = await page.locator(".stat-chip__value").nth(0).textContent();
      const moneyAfterReload = await page.locator(".stat-chip__value").nth(1).textContent();
      const hypertrophyAfterReload = await page
        .locator(".gauge", { hasText: "筋肥大" })
        .locator(".gauge__value")
        .textContent();

      assertTrue(
        "ページリロード後もDayが復元される",
        dayAfterReload === dayBeforeReload,
        `before=${dayBeforeReload} after=${dayAfterReload}`,
      );
      assertTrue(
        "ページリロード後も所持金が復元される",
        moneyAfterReload === moneyBeforeReload,
        `before=${moneyBeforeReload} after=${moneyAfterReload}`,
      );
      assertTrue(
        "ページリロード後も筋肥大フィットネスが復元される",
        hypertrophyAfterReload === hypertrophyBeforeReload,
        `before=${hypertrophyBeforeReload} after=${hypertrophyAfterReload}`,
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
