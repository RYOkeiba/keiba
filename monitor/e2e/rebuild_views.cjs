const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const base = process.env.MONITOR_URL || "http://127.0.0.1:4173/";
(async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [390, 1280]) {
      const page = await browser.newPage({ viewport: { width, height: 844 } });
      const errors = [];
      page.on("pageerror", error => errors.push(error.message));
      await page.goto(base);
      const nav = page.getByRole("navigation");
      for (const [tab, heading] of [["収支", "仮想収支"], ["進化", "進化の記録"], ["運用", "運用状況"], ["戦略", "戦略の比較"]]) {
        await nav.getByRole("button", { name: new RegExp(tab) }).click();
        await page.getByRole("heading", { name: heading, exact: true }).waitFor();
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0, heading + " horizontal overflow");
        if (tab === "収支") {
          for (const title of ["中央（JRA）", "地方", "合計", "地方精算台帳", "払戻カレンダー"]) {
            await page.getByRole("heading", { name: title, exact: true }).waitFor();
          }
          const totalCard = page.getByRole("heading", { name: "合計", exact: true }).locator("..");
          assert.doesNotMatch(await totalCard.innerText(), /回収率|ROI/);
        }
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log("Rebuild views PASS:", width);
    }
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
