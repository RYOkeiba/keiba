// L1 誤差分析（自律改善ループ。決定的・ネットワーク不使用）。
// 精算済みレースについて、外した要因を分類し monitor/public/loop/error_analysis.json を生成する。
// 同じ入力からは必ず同じ出力（race_id 順、キー順固定）。金額の判定は ticketFormat.js（案F）に従う。
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const monitorRoot = path.resolve(here, '..');
const tf = await import(pathToFileURL(path.join(monitorRoot, 'src/lib/ticketFormat.js')).href);

export function classify(race) {
  const plan = tf.getTicketPlan(race);
  const s = tf.settleHistory(race, plan);
  const marks = race.final_ticket_odds?.marks ?? {};
  const ent = race.entries ?? [];
  const markOf = (m) => (ent.find((e) => e.mark === m)?.umaban ?? (marks[m] ? marks[m][0] : null));
  const top3 = (race.final_ticket_odds?.finish ?? []).map(Number).slice(0, 3);
  const honmei = markOf('◎');
  const honmeiIn = top3.includes(honmei);
  const st = tf.stampFor(race);
  let cause;
  if (plan.reason === '見送り（★なし）') cause = '見送り（★なし）';
  else if (typeof s.stake !== 'number' || s.stake <= 0) cause = '未精算';
  else if (s.payout > 0) cause = '的中';
  else if (!honmeiIn) cause = '◎が3着外（印の誤り）';
  else cause = '◎は3着内だが買い目の相手が3着外（相手の選択）';
  return {
    race_id: race.race_id,
    race_name: race.race_name,
    race_date: race.race_date,
    status: st.skipped ? 'skipped' : (st.hit === null ? 'unsettled' : (st.hit ? 'hit' : 'miss')),
    cause,
    honmei,
    top3,
    honmei_in_top3: honmeiIn,
    stake: typeof s.stake === 'number' ? s.stake : 0,
    payout: typeof s.payout === 'number' ? s.payout : 0,
    profit: typeof s.profit === 'number' ? s.profit : 0,
  };
}

export function analyze(races) {
  const seen = new Set();
  const rows = [];
  for (const r of races) {
    if (!r?.race_id || seen.has(r.race_id)) continue;
    seen.add(r.race_id);
    rows.push({ ...classify(r), grade: r.grade ?? null });
  }
  rows.sort((a, b) => (a.race_id < b.race_id ? -1 : a.race_id > b.race_id ? 1 : 0));
  const causes = {};
  for (const x of rows) causes[x.cause] = (causes[x.cause] ?? 0) + 1;
  const sorted = Object.fromEntries(Object.entries(causes).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)));
  // セグメント別（格付け・馬場）の深掘り。標本が MIN_N 未満の区分は「標本不足」として数を明示する（比率を断定しない）。
  const MIN_N = 3;
  const seg = (keyOf) => {
    const g = {};
    for (const x of rows) { const k = keyOf(x); g[k] = g[k] ?? { n: 0, hit: 0, profit: 0 }; g[k].n += 1; if (x.status === 'hit') g[k].hit += 1; g[k].profit += x.profit; }
    return Object.fromEntries(Object.keys(g).sort().map((k) => [k, { ...g[k], sufficient: g[k].n >= MIN_N }]));
  };
  const byGrade = seg((x) => x.grade ?? '不明');
  // 馬単位（決定 2026-12-02 項目5）: 印を付けた各馬が3着内だったか、印ごとの的中率。標本が MIN_N 未満は「標本不足」。
  const horses = [];
  for (const r of races) {
    const finish = (r.final_ticket_odds?.finish ?? []).map(Number).slice(0, 3);
    const ent = r.entries ?? [];
    const marksByUma = Object.fromEntries(ent.filter((e) => e.mark).map((e) => [e.umaban, e.mark]));
    for (const [uma, mark] of Object.entries(marksByUma)) {
      const u = Number(uma);
      if (finish.length < 3) continue;
      horses.push({ race_id: r.race_id, mark, umaban: u, finish_pos: finish.includes(u) ? finish.indexOf(u) + 1 : null, in3: finish.includes(u) });
    }
  }
  horses.sort((a, b) => (a.race_id < b.race_id ? -1 : a.race_id > b.race_id ? 1 : a.umaban - b.umaban));
  const byMark = {};
  for (const h of horses) { const g = (byMark[h.mark] = byMark[h.mark] ?? { n: 0, in3: 0 }); g.n += 1; if (h.in3) g.in3 += 1; }
  for (const k of Object.keys(byMark)) byMark[k].sufficient = byMark[k].n >= MIN_N;
  return { method: 'ladder_F', n_races: rows.length, causes: sorted, by_grade: byGrade, by_mark_in3: Object.fromEntries(Object.keys(byMark).sort().map((k) => [k, byMark[k]])), horses, min_n_for_segment: MIN_N, rows };
}

function loadRaces() {
  const pub = path.join(monitorRoot, 'public');
  const dash = JSON.parse(fs.readFileSync(path.join(pub, 'dashboard_data.json'), 'utf8'));
  const sup = JSON.parse(fs.readFileSync(path.join(pub, 'historical_supplement.json'), 'utf8'));
  const rs = sup.retrospective_settlement ?? {};
  return [...(sup.races ?? []), ...dash.timeline.races, ...dash.results].map((r) => ({ ...r, final_ticket_odds: r.final_ticket_odds ?? rs[r.race_id] }));
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  if (process.argv.includes('--selftest')) {
    const races = loadRaces();
    const out = analyze(races);
    const byName = Object.fromEntries(out.rows.map((x) => [x.race_name, x]));
    const jc = byName['ジャパンカップ'];
    const tokyo = byName['東京スポーツ杯2歳S'];
    if (!jc || jc.cause !== '◎が3着外（印の誤り）' || jc.payout !== 0) throw new Error('JC 分類が不正: ' + JSON.stringify(jc));
    if (!tokyo || tokyo.status !== 'hit' || tokyo.cause !== '的中' || tokyo.profit !== 6400) throw new Error('東スポ杯 分類が不正');
    const sk = byName['みやこS'];
    if (!sk || sk.status !== 'skipped') throw new Error('見送り分類が不正');
    const again = analyze(races);
    if (JSON.stringify(again) !== JSON.stringify(out)) throw new Error('非決定的');
    const sum = out.rows.reduce((a, x) => a + x.profit, 0);
    if (sum !== -23600) throw new Error('損益合計が不一致: ' + sum);
    if (!out.horses || out.horses.length === 0) throw new Error('馬単位の集計が空');
    if (out.horses.some((h) => h.in3 !== (h.finish_pos !== null))) throw new Error('馬単位の3着内判定が不一致');
    console.log('error_analysis selftest OK（分類・見送り・的中・決定性・損益合計・馬単位）');
  } else {
    const out = analyze(loadRaces());
    const dir = path.join(monitorRoot, 'public', 'loop');
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, 'error_analysis.json'), JSON.stringify(out, null, 1) + '\n', 'utf8');
    console.log('wrote public/loop/error_analysis.json', out.n_races, 'races');
  }
}
