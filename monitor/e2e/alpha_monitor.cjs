const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fixture = require("../public/dashboard_data.json");
const base = process.env.MONITOR_URL || "http://localhost:4173/";

(async () => {
  const browser = await chromium.launch();
  try {
    for (const variant of ["missing", "waiting", "survivor", "exhausted", "failed"]) {
      const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
      const errors = [];
      page.on("pageerror", e => errors.push(String(e)));
      const data = JSON.parse(JSON.stringify(fixture));
      delete data.alpha_factory;
      if (variant === "waiting") data.alpha_factory = { execution: "SKIPPED_NO_CACHE", survivors: [] };
      if (variant === "survivor" || variant === "failed") data.alpha_factory = {
        execution: "COMPLETE", state: "BATCH_COMPLETE", batch: 1, n_hypotheses: 72,
        n_killed: 71, n_survivors: 1, zero_streak: 0, data_exhausted: false,
        last_run_at: "2026-12-01T01:00:00Z", last_conclusion: "success",
        survivors: [{filter: "turf", threshold: .015, rule: "top1", n: 120,
          roi: 1.4, trimmed_roi: 1.2, ci95_lower: 1.1}],
      };
      if (variant === "exhausted") data.alpha_factory = {
        execution: "SKIPPED_COMPLETED_FAMILY", state: "DATA_EXHAUSTED", batch: 3,
        n_hypotheses: 72, n_killed: 72, n_survivors: 0, zero_streak: 3,
        data_exhausted: true, survivors: [],
      };
      if (variant === "failed") Object.assign(data.alpha_factory, {last_conclusion: "failure", build_status: "failure"});
      await page.route("**/dashboard_data.json", r => r.fulfill({
        status: 200, contentType: "application/json", body: JSON.stringify(data),
      }));
      await page.goto(base);
      await page.getByRole("button", {name: "進化"}).click();
      const card = page.getByTestId("alpha-factory");
      await card.waitFor();
      const text = await card.innerText();
      assert.match(text, /アルファ工場/);
      if (variant === "missing") assert.ok(text.includes(require("../src/components/alpha-labels.json").UNAVAILABLE));
      if (variant === "waiting") assert.ok(text.includes(require("../src/components/alpha-labels.json").SKIPPED_NO_CACHE));
      if (variant === "survivor") {
        assert.match(text, /71/);
        assert.match(text, /10:00:00/);
        assert.equal(await card.getByTestId("alpha-survivor").count(), 1);
        assert.match(text, /140\.0%/);
      }
      if (variant === "failed") {
        assert.match(text, /履歴構築ジョブ：異常停止/);
        assert.match(text, /最新の探索は停止 — failure/);
        assert.equal(await card.getByTestId("alpha-survivor").count(), 1);
      }
      if (variant === "exhausted") {
        assert.match(text, /DATA_EXHAUSTED/);
        assert.match(text, /生存候補なし/);
      }
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth-window.innerWidth), 0);
      assert.deepEqual(errors, []);
      await page.close();
      console.log("alpha mobile E2E PASS:", variant);
    }
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
