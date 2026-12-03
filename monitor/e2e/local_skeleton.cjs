// LOCAL 骨格レコード（timeline 未着）でもアプリが白画面にならないことの E2E。
// 使い方: (monitor/で) npm run build && npx vite preview --port 4173 & node e2e/local_skeleton.cjs
// public/local_races.json の実ファイルを使う（route では差し替えない）。
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const base = process.env.MONITOR_URL || "http://localhost:4173/";

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    await page.goto(base);
    // 地方の骨格レースがタイムラインに出て、未着の処理履歴が空状態表示になること
    await page.getByRole("button", { name: "進行" }).click();
    await page.waitForTimeout(500);
    const body = await page.locator("body").innerText();
    assert.ok(body.includes("ジェムストーン賞"), "LOCAL skeleton race should appear in timeline");
    assert.ok(body.includes("処理履歴未着"), "empty timeline should show the empty-state label");
    // 白画面回帰の本体: 「進化」ボタンが操作できること（alpha_monitor.cjs:33 の再現条件）
    await page.getByRole("button", { name: "進化" }).click();
    await page.getByTestId("alpha-factory").waitFor();
    assert.deepEqual(errors, []);
    console.log("local skeleton E2E PASS");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exitCode = 1; });
