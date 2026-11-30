// モニターのE2E(PDCA#15 合格基準4)。ヘッドレスChromium 390x844で、ビルド成果物(dist)を配信して検証する。
// 使い方: node e2e/e2e.mjs [baseUrl] [screenshotDir]   例: node e2e/e2e.mjs http://127.0.0.1:4173/ /tmp/shots
import { createRequire } from 'node:module'
import fs from 'node:fs'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')

const BASE = process.argv[2] || 'http://127.0.0.1:4173/'
const SHOTS = process.argv[3] || ''
const W = 390, H = 844
const FRAME_BG = { 1: '#ffffff', 2: '#111111', 3: '#e11d2e', 4: '#1e5bd8', 5: '#f5d90a', 6: '#12a150', 7: '#f97316', 8: '#f472b6' }
const hex = (rgb) => '#' + rgb.match(/\d+/g).slice(0, 3).map((n) => Number(n).toString(16).padStart(2, '0')).join('')

const results = []
const check = (name, ok, detail = '') => { results.push({ name, ok: !!ok, detail }); if (!ok) console.log(`  ✗ ${name} ${detail}`); else console.log(`  ✓ ${name}`) }

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 2, isMobile: true, hasTouch: true })
const page = await ctx.newPage()
const consoleErrors = [], pageErrors = [], failed = [], badResponses = []
page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') consoleErrors.push(`${m.type()}: ${m.text()}`) })
page.on('pageerror', (e) => pageErrors.push(String(e)))
page.on('requestfailed', (r) => failed.push(`${r.url()} ${r.failure()?.errorText}`))
page.on('response', (r) => { if (r.status() >= 400) badResponses.push(`${r.status()} ${r.url()}`) })

const shot = async (name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${name}.png` }) } }

// 横溢れ検査: 文書全体のscrollWidth/clientWidthと、全要素の矩形がビューポート内か
async function overflowReport(label) {
  const r = await page.evaluate((vw) => {
    const de = document.documentElement
    const offenders = []
    for (const el of document.querySelectorAll('body *')) {
      const cs = getComputedStyle(el)
      if (cs.display === 'none' || cs.visibility === 'hidden') continue
      const b = el.getBoundingClientRect()
      if (b.width === 0 && b.height === 0) continue
      if (b.right > vw + 0.5 || b.left < -0.5) offenders.push(`${el.tagName.toLowerCase()}[${el.getAttribute('data-testid') || el.className?.toString().slice(0, 30)}] L${b.left.toFixed(0)} R${b.right.toFixed(0)}`)
    }
    return { scrollW: de.scrollWidth, clientW: de.clientWidth, bodyScrollW: document.body.scrollWidth, offenders: offenders.slice(0, 6), n: offenders.length }
  }, W)
  check(`横溢れ0: ${label}`, r.scrollW <= r.clientW && r.bodyScrollW <= r.clientW && r.n === 0, JSON.stringify(r))
}

await page.goto(BASE, { waitUntil: 'networkidle' })
await page.waitForSelector('[data-testid="hud"]')
check('viewport 390×844', page.viewportSize().width === W && page.viewportSize().height === H)

// --- HUD・相棒 ---
for (const id of ['ai-level', 'hud-pl', 'hud-roi', 'countdown', 'companion-bubble', 'companion-avatar']) {
  check(`HUD要素が表示: ${id}`, await page.locator(`[data-testid="${id}"]`).first().isVisible())
}
check('HUDにバックテスト明記', (await page.locator('[data-testid="hud"]').innerText()).includes('バックテスト'))
check('相棒の表情属性', ['neutral', 'happy', 'think', 'alert'].includes(await page.locator('[data-testid="companion-avatar"]').getAttribute('data-expression')))
check('相棒の吹き出しに実況テキスト', (await page.locator('[data-testid="companion-message"]').innerText()).length > 5)
check('次走カウントダウン文言', /^(あと\d+日\d+時間|あと\d+時間\d+分|あと\d+分|発走済み)$/.test((await page.locator('[data-testid="countdown"]').innerText()).trim()))
await overflowReport('HUD(進行タブ)')
await page.locator('[data-testid="companion-bubble"]').click()
await page.waitForSelector('[data-testid="companion-popover"]')
check('吹き出しタップで詳細ポップオーバー(進捗バー+ステップ)', (await page.locator('[data-testid="progress-fill"]').count()) === 1 && (await page.locator('[data-testid="agent-steps"] li').count()) >= 4)
check('ポップオーバーに直近の自己分析', await page.locator('[data-testid="companion-postmortem"]').isVisible())
await overflowReport('相棒ポップオーバー展開')
await shot('01-companion-popover')
await page.locator('[data-testid="companion-bubble"]').click()
check('ポップオーバーが閉じる', (await page.locator('[data-testid="companion-popover"]').count()) === 0)

// --- 全5タブ ---
const TABS = ['timeline', 'picks', 'results', 'bankroll', 'evolution']
for (const t of TABS) {
  await page.locator(`[data-testid="nav-${t}"]`).click()
  await page.waitForSelector(`[data-testid="tab-${t}"]`)
  check(`タブ表示: ${t}`, await page.locator(`[data-testid="tab-${t}"]`).isVisible())
  check(`ナビ現在地: ${t}`, (await page.locator(`[data-testid="nav-${t}"]`).getAttribute('aria-current')) === 'page')
  await overflowReport(`タブ ${t}`)
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
  await overflowReport(`タブ ${t}(最下部)`)
  await page.evaluate(() => window.scrollTo(0, 0))
  await shot(`02-${t}`)
}
// タップ領域44px以上
const small = await page.evaluate(() => [...document.querySelectorAll('[data-testid^="nav-"]')].filter((b) => b.getBoundingClientRect().height < 44).length)
check('ナビのタップ領域≥44px', small === 0)

// --- 進行タブ ---
await page.locator('[data-testid="nav-timeline"]').click()
check('進行: Depthバッジ(Lv.1〜3)', (await page.locator('[data-testid="tab-timeline"] [data-testid="depth-badge"]').count()) >= 1)
check('進行: 逆算タイムライン5フェーズ', (await page.locator('[data-testid="phase-list"] li').count()) === 5)
check('進行: 次走の馬場・距離が表示(ダート1800m)', (await page.locator('[data-testid="tab-timeline"] [data-testid="race-card"]').first().innerText()).includes('ダート1800m'))
check('進行: 次走のDepthが条件台帳と一致(Lv.1〜3)', /Depth Lv\.[123]/.test(await page.locator('[data-testid="tab-timeline"] [data-testid="depth-badge"]').first().innerText()))
{
  const dash2 = await (await page.request.get(BASE + 'dashboard_data.json')).json()
  const t0 = dash2.timeline[0]
  const shown = (await page.locator('[data-testid="plan-list"]').first().locator('li').allInnerTexts()).map((x) => x.replace(/^[✓×]\s*/, '').replace('(未実装)', '').trim())
  check('進行: 収集計画が深度に応じた項目(データの計画と一致、未実装を明示)', JSON.stringify(shown) === JSON.stringify(t0.plan.map((i) => i.label)) && t0.plan.every((i) => i.status === 'implemented' || i.label === '調教評価'), JSON.stringify(shown))
}
check('進行: 自動パイプライン稼働状況', await page.locator('[data-testid="pipeline-card"]').isVisible())
check('進行: 稼働を偽らない(待機中表示)', (await page.locator('[data-testid="pipeline-card"]').innerText()).includes('待機中'))

// --- 予想タブ ---
await page.locator('[data-testid="nav-picks"]').click()
check('予想: 印(◎○▲軸)', (await page.locator('[data-testid="marks"]').first().innerText()).includes('◎'))
check('予想: 能力バー(S〜D)', (await page.locator('[data-testid="ability-bar"]').count()) >= 3)
check('予想: 推奨買い目の表示', (await page.locator('[data-testid="tab-picks"]').innerText()).includes('推奨'))
check('予想: 未来レースの予想を出さない', (await page.locator('[data-testid="tab-picks"]').innerText()).includes('予想はまだありません'))

// --- 戦績タブ ---
await page.locator('[data-testid="nav-results"]').click()
check('戦績: HITスタンプ', (await page.locator('[data-testid="hit-stamp"]').count()) >= 3)
check('戦績: 自己分析タグ', (await page.locator('[data-testid="postmortem-tags"]').count()) >= 5)
const labels = await page.locator('[data-testid="hit-stamp"]').evaluateAll((els) => els.map((e) => e.getAttribute('data-hit')))
check('戦績: HIT/MISS/未精算のいずれかのみ(未精算を精算済みと偽らない)', labels.length >= 3 && labels.every((l) => ['HIT', 'MISS', '未精算'].includes(l)), JSON.stringify([...new Set(labels)]))

// --- 収支タブ ---
await page.locator('[data-testid="nav-bankroll"]').click()
check('収支: KPIカード4枚', (await page.locator('[data-testid="kpi-grid"] section').count()) === 4)
check('収支: SVG資産推移', await page.locator('[data-testid="bankroll-chart"]').isVisible())
check('収支: 券種別・月別', (await page.locator('[data-testid="by-ticket"] li').count()) >= 2 && (await page.locator('[data-testid="by-month"] li').count()) >= 6)
await page.locator('[data-testid="scope-live"]').click()
check('収支: 実戦は未連携と明示(バックテストと分離)', (await page.locator('[data-testid="live-panel"]').innerText()).includes('未連携'))
await overflowReport('収支(実戦・未連携)')
await page.locator('[data-testid="scope-backtest"]').click()

// --- 進化タブ ---
await page.locator('[data-testid="nav-evolution"]').click()
check('進化: 年表', (await page.locator('[data-testid="chronicle"] li').count()) >= 8)
await page.locator('[data-testid="skill-sealed"]').click()
check('進化: 封印スキル図鑑', (await page.locator('[data-testid="skills"] li').count()) >= 3)
await page.locator('[data-testid="skill-acquired"]').click()
check('進化: 獲得スキル図鑑', (await page.locator('[data-testid="skills"] li').count()) >= 5)
check('進化: 世代間比較', await page.locator('[data-testid="generations"]').isVisible())
check('進化: AI自律提案パネル', await page.locator('[data-testid="autonomous-panel"]').isVisible())
check('進化: 起票された新属性仮説', (await page.locator('[data-testid="backlog"] li').count()) >= 3)
await page.locator('[data-testid="backlog"] li button').first().click()
check('進化: 提案の詳細(昇格ゲート)展開', (await page.locator('[data-testid="backlog"]').innerText()).includes('昇格ゲート'))
check('進化: 収集深度の引き上げ履歴', (await page.locator('[data-testid="depth-history"] li').count()) >= 1)
check('進化: 深度の判定規則(v3)を表示', (await page.locator('[data-testid="depth-rule"]').innerText()).includes('v3'))
check('進化: 昇格にオーナー承認が必要と明示', (await page.locator('[data-testid="autonomous-panel"]').innerText()).includes('オーナー承認'))
await overflowReport('進化(提案展開)')
await shot('03-evolution-autonomous')

// --- レース詳細ボトムシート(どのタブのカードからも開く) ---
const framesSeen = new Map()
async function collectFrames() {
  const arr = await page.evaluate(() => [...document.querySelectorAll('[data-testid="race-sheet"] [data-testid="frame-chip"]')].map((e) => [e.getAttribute('data-draw'), getComputedStyle(e).backgroundColor]))
  for (const [d, c] of arr) if (d) framesSeen.set(d, hex(c))
}
for (const t of ['timeline', 'picks', 'results']) {
  await page.locator(`[data-testid="nav-${t}"]`).click()
  const cards = page.locator(`[data-testid="tab-${t}"] [data-testid="race-card"] button`)
  const n = await cards.count()
  check(`ボトムシート: ${t}にレースカード`, n >= 1)
  for (let i = 0; i < Math.min(n, t === 'timeline' ? 1 : 4); i++) {
    await page.locator(`[data-testid="tab-${t}"] [data-testid="race-card"] button`).nth(i).click()
    await page.waitForSelector('[data-testid="race-sheet"]')
    for (const k of [1, 2, 3]) {
      await page.locator(`[data-testid="sheet-tab-${k}"]`).click()
      await overflowReport(`シート ${t}#${i} セクション${k}`)
      if (k === 1) await collectFrames()
    }
    if (i === 0) {
      await page.locator('[data-testid="sheet-tab-1"]').click(); await shot(`04-sheet-${t}-entries`)
      await page.locator('[data-testid="sheet-tab-2"]').click(); await shot(`05-sheet-${t}-bets`)
      await page.locator('[data-testid="sheet-tab-3"]').click(); await shot(`06-sheet-${t}-notes`)
    }
    await page.locator('[data-testid="sheet-close"]').click()
    check(`シートを閉じる(${t}#${i})`, (await page.locator('[data-testid="race-sheet"]').count()) === 0)
  }
}
// シートの内容(戦績の1件目)
await page.locator('[data-testid="nav-results"]').click()
await page.locator('[data-testid="tab-results"] [data-testid="race-card"] button').first().click()
check('シート: 出馬表&能力バー', (await page.locator('[data-testid="entry-list"] li').count()) >= 5 && (await page.locator('[data-testid="race-sheet"] [data-testid="ability-bar"]').count()) >= 5)
await page.locator('[data-testid="sheet-tab-2"]').click()
check('シート: 買い目&答え合わせ(HIT/MISS/未精算)', (await page.locator('[data-testid="bet-list"] [data-testid="hit-stamp"]').count()) >= 2)
await page.locator('[data-testid="sheet-tab-3"]').click()
const pbox = await page.locator('[data-testid="postmortem-box"]').innerText()
check('シート: 収集データ&自己分析(タグ・不足していた情報属性・深度)', pbox.includes('自己分析') && pbox.includes('不足していた情報属性') && /Lv\.[123]/.test(pbox), pbox.slice(0, 80))
await page.keyboard.press('Escape')
check('Escapeでシートが閉じる', (await page.locator('[data-testid="race-sheet"]').count()) === 0)
// 次走(HUD)からも開く + 未来レースに結果を出さない
await page.locator('[data-testid="hud-next"]').click()
await page.waitForSelector('[data-testid="race-sheet"]')
check('HUDの次走からシートが開く', await page.locator('[data-testid="race-sheet"]').isVisible())
await page.locator('[data-testid="sheet-tab-2"]').click()
check('未来レース: 買い目・結果なし', (await page.locator('[data-testid="race-sheet"]').innerText()).includes('未来レースの買い目・結果はありません'))
await page.locator('[data-testid="sheet-tab-3"]').click()
check('未来レース: 収集の予定(Depth)を表示', (await page.locator('[data-testid="notes-section"]').innerText()).includes('収集の予定'))
const sheetPlan = (await page.locator('[data-testid="sheet-plan"] li').allInnerTexts()).map((t) => t.replace(/^[✓×]\s*/, '').replace('(未実装)', '').trim())
const dash = await (await page.request.get(BASE + 'dashboard_data.json')).json()
const up = dash.timeline[0]
const expectN = { 1: 1, 2: 5, 3: 8 }[up.depth_level]
check('未来レース: シートの収集計画=データの計画(件数が深度に従い、各項目名が一致)', sheetPlan.length === expectN && JSON.stringify(sheetPlan) === JSON.stringify(up.plan.map((i) => i.label)), JSON.stringify({ sheetPlan, expectN, depth: up.depth_level }))
await page.locator('[data-testid="sheet-close"]').click()

// --- 数値の等幅・枠番カラー ---
const tabNums = await page.evaluate(() => { const els = [...document.querySelectorAll('[data-num]')]; return { n: els.length, bad: els.filter((e) => !getComputedStyle(e).fontVariantNumeric.includes('tabular-nums')).length } })
check('数値要素にtabular-nums', tabNums.n >= 20 && tabNums.bad === 0, JSON.stringify(tabNums))
const wrongFrames = [...framesSeen].filter(([d, c]) => FRAME_BG[d] !== c)
check('枠番カラー(JRA)が正しい', framesSeen.size >= 6 && wrongFrames.length === 0, `seen=${[...framesSeen.keys()].sort().join(',')} wrong=${JSON.stringify(wrongFrames)}`)

// --- ブラウザのエラー ---
check('コンソールエラー・警告0件', consoleErrors.length === 0, consoleErrors.slice(0, 3).join(' | '))
check('pageerror 0件', pageErrors.length === 0, pageErrors.slice(0, 3).join(' | '))
check('失敗リクエスト0件', failed.length === 0, failed.slice(0, 3).join(' | '))
check('HTTP 4xx/5xx 0件', badResponses.length === 0, badResponses.slice(0, 3).join(' | '))

await browser.close()
const ng = results.filter((r) => !r.ok)
console.log(`\nE2E: ${results.length - ng.length}/${results.length} PASS` + (ng.length ? `、FAIL ${ng.length}` : ''))
fs.writeFileSync(process.env.E2E_REPORT || '/tmp/e2e_report.json', JSON.stringify({ total: results.length, failed: ng, framesSeen: [...framesSeen] }, null, 1))
process.exit(ng.length ? 1 : 0)
