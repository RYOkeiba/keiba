// 使い方: (monitor/で) npm run build && npx vite preview --port 4173 & node e2e/e2e_monitor.cjs
// playwrightは環境のグローバルインストール(require('playwright'))を前提とする。
const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const consoleErrors = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('pageerror', (err) => consoleErrors.push(String(err)));

  await page.goto(process.env.MONITOR_URL || 'http://localhost:4173/', { waitUntil: 'networkidle' });
  await page.waitForSelector('text=クロード', { timeout: 5000 });

  const results = {};

  const tabs = [
    { key: 'timeline', label: '進行' },
    { key: 'picks', label: '予想' },
    { key: 'results', label: '戦績' },
    { key: 'bankroll', label: '収支' },
    { key: 'evolution', label: '進化' },
  ];

  for (const t of tabs) {
    await page.click(`nav button:has-text("${t.label}")`);
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    const bodyText = await page.locator('body').innerText();
    results[t.key] = { overflowPx: overflow, hasContent: bodyText.length > 100 };
  }

  // tap target size check for bottom nav buttons
  const navButtons = await page.$$('nav button');
  const tapSizes = [];
  for (const btn of navButtons) {
    const box = await btn.boundingBox();
    tapSizes.push(box ? box.height : null);
  }
  results.navTapHeights = tapSizes;

  // race detail sheet open/close
  await page.click(`nav button:has-text("進行")`);
  await page.waitForTimeout(300);
  const raceCard = await page.$('button:has(h3)');
  if (raceCard) {
    await raceCard.click();
    await page.waitForTimeout(300);
    const sheetVisible = await page.isVisible('text=出馬表＆能力ゲージ');
    results.sheetOpened = sheetVisible;
    const closeBtn = await page.$('button[aria-label="閉じる"]');
    if (closeBtn) {
      await closeBtn.click();
      await page.waitForTimeout(300);
      results.sheetClosed = !(await page.isVisible('text=出馬表＆能力ゲージ'));
    }
  } else {
    results.sheetOpened = 'no_race_card_found';
  }

  // Validate allocation and the detail/aggregate reconciliation against the archived race.
  await page.getByRole('button', { name: /戦績/ }).click();
  const resultCard = page.getByRole('button').filter({ has: page.getByRole('heading', { name: 'エリザベス女王杯', exact: true }) });
  for (const summary of ['投資 ¥10,000', '払戻 ¥0', '損益 -¥10,000']) {
    if (!(await resultCard.getByText(summary, { exact: true }).isVisible())) throw new Error('Missing result card value: ' + summary);
  }
  await page.locator('header').getByText('旧方式の戦績', { exact: true }).waitFor();
  await resultCard.click();
  await page.getByRole('button', { name: '買い目＆結果', exact: true }).click();
  const sheet = page.getByRole('heading', { name: 'AI買い目（仮想）' });
  await sheet.waitFor();
  const table = page.getByRole('table');
  // 案F（全期間適用、持ち主追加指示 2026-12-02）: ワイド5点・合計10,000円。
  const wideRows = await table.getByRole('row').filter({ hasText: /ワイド/ }).count();
  if (wideRows !== 5 || !(await table.getByRole('row', { name: /合計.*5.*10,000/ }).isVisible())) {
    throw new Error('Expected five wide tickets totaling ¥10,000 (案F)');
  }
  for (const [label, amount] of [['投資', '¥10,000'], ['払戻', '¥0'], ['損益', '-¥10,000']]) {
    const value = page.getByText(label, { exact: true }).locator('..').getByText(amount, { exact: true });
    if (!(await value.isVisible())) throw new Error('Missing settlement value: ' + label + ' ' + amount);
  }
  await page.getByRole('button', { name: '閉じる', exact: true }).click();
  await page.getByRole('button', { name: /収支/ }).click();
  await page.getByRole('listitem').filter({ hasText: /エリザベス女王杯.*-¥10,000/ }).waitFor();
  await page.getByRole('button', { name: /進行/ }).click();

  // companion bubble tap -> popover
  await page.click('text=クロード');
  await page.waitForTimeout(200);
  results.companionPopoverOpened = await page.isVisible('text=進捗');

  results.consoleErrors = consoleErrors;

  console.log(JSON.stringify(results, null, 2));
  await browser.close();
})();
