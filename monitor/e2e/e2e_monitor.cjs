// 新ダッシュボードの収支・戦績の検証: HUD、ストリーム別カード、払戻カレンダー、戦績一覧。
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const base = process.env.MONITOR_URL || "http://127.0.0.1:4173/";
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(base);
    await page.getByRole("heading", { name: "競馬AI運用モニター" }).waitFor();
    await page.getByText("回収率").first().waitFor();
    const nav = page.getByRole("navigation");
    await nav.getByRole("button", { name: "戦績", exact: true }).click();
    await page.getByRole("button", { name: /菊花賞/ }).first().waitFor();
    await nav.getByRole("button", { name: "収支", exact: true }).click();
    for (const title of ["中央（JRA）", "地方", "合計", "地方精算台帳", "払戻カレンダー"]) {
      await page.getByRole("heading", { name: title, exact: true }).waitFor();
    }
    const totalCard = page.getByRole("heading", { name: "合計", exact: true }).locator("..");
    assert.doesNotMatch(await totalCard.innerText(), /回収率|ROI/);
    assert.deepEqual(errors, []);
    console.log("Monitor e2e PASS");
  } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exitCode = 1; });
