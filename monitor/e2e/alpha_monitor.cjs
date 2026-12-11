// 新ダッシュボードの基本検証: 起動、全タブ遷移、地方レースの詳細が白画面にならないこと。
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const base = process.env.MONITOR_URL || "http://127.0.0.1:4173/";
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(base);
    await page.getByRole("heading", { name: "競馬AI運用モニター" }).waitFor();
    const nav = page.getByRole("navigation");
    // 地方の骨格レコード（timeline なし）を開いても落ちないこと（白画面回帰）。
    await page.getByRole("button", { name: /ジェムストーン賞/ }).first().click();
    await page.locator("h2").filter({ hasText: /^ジェムストーン賞$/ }).waitFor();
    await page.locator("div.fixed.inset-0").getByText("処理履歴未着").waitFor();
    await page.getByRole("button", { name: "閉じる" }).click();
    for (const [tab, marker] of [
      ["予想", null], ["戦績", null], ["収支", "地方精算台帳"], ["進化", "進化の記録"], ["運用", "運用状況"], ["戦略", "戦略の比較"], ["進行", /処理タイムライン/],
    ]) {
      await nav.getByRole("button", { name: tab, exact: true }).click();
      if (marker) await page.getByRole("heading", { name: marker }).waitFor();
      await page.waitForTimeout(150);
    }
    assert.deepEqual(errors, []);
    console.log("Alpha monitor PASS");
  } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exitCode = 1; });
