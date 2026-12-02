// Historical simulations and newly locked previews use the same ticket-format allocation.
const number = (value) => Number(String(value).match(/^\s*(\d+)/)?.[1]);
const key = (type, numbers) => type + ':' + [...numbers].sort((a, b) => a - b).join('-');

export function buildTicketsF(entries, archivedMarks) {
  const pick = (mark) => (archivedMarks?.[mark] ?? entries.filter((entry) => entry.mark === mark).map((entry) => entry.umaban)).map(number);
  const [win, second, third] = ['◎', '○', '▲'].map(pick);
  const star = pick('★');
  const marked = [...win, ...second, ...third, ...star];
  if ([win, second, third].some((picks) => picks.length !== 1) || star.length > 1 ||
      marked.some((value) => !Number.isInteger(value) || value <= 0) || new Set(marked).size !== marked.length) {
    return { reason: '公式印不足' };
  }
  if (star.length === 0) return { reason: '見送り（★なし）' };
  // 標準買い目 案F（ワイド梯子）。◎○▲★の4頭、1レース10,000円、全てワイド5点。
  // ◎-○ 3,000 / ◎-▲ 2,500 / ◎-★ 2,000 / ○-▲ 1,500 / ▲-★ 1,000。
  const [s1] = star;
  return { tickets: [
    { type: 'wide', numbers: [win[0], second[0]], amount: 3000 },
    { type: 'wide', numbers: [win[0], third[0]], amount: 2500 },
    { type: 'wide', numbers: [win[0], s1], amount: 2000 },
    { type: 'wide', numbers: [second[0], third[0]], amount: 1500 },
    { type: 'wide', numbers: [third[0], s1], amount: 1000 },
  ] };
}

export function buildTicketsLegacy(entries, archivedMarks) {
  const pick = (mark) => (archivedMarks?.[mark] ?? entries.filter((entry) => entry.mark === mark).map((entry) => entry.umaban)).map(number);
  const [win, second, third] = ['◎', '○', '▲'].map(pick);
  const last = [...pick('★'), ...pick('△')];
  const marked = [...win, ...second, ...third, ...last];
  if ([win, second, third].some((picks) => picks.length !== 1) || last.length === 0 ||
      marked.some((value) => !Number.isInteger(value) || value <= 0) || new Set(marked).size !== marked.length) {
    return { reason: '公式印不足' };
  }
  const axis = win[0];
  const partners = [second[0], third[0]];
  const trio = new Map();
  for (const partner of partners) {
    for (const other of [...partners, ...last]) {
      if (other === partner) continue;
      const numbers = [axis, partner, other].sort((a, b) => a - b);
      trio.set(key('trio', numbers), numbers);
    }
  }
  const trioStake = Math.floor(2500 / trio.size / 100) * 100;
  if (trioStake < 100) return { reason: '3連複の点数超過' };
  return { tickets: [
    { type: 'wide', numbers: [axis, second[0]], amount: 4000 },
    { type: 'wide', numbers: [axis, third[0]], amount: 2000 },
    { type: 'win', numbers: [axis], amount: 1500 },
    ...Array.from(trio.values(), (numbers) => ({ type: 'trio', numbers, amount: trioStake })),
  ] };
}

export function ticketTotal(tickets) {
  return tickets.reduce((sum, ticket) => sum + ticket.amount, 0);
}

export function getTicketPlan(race) {
  if (race.ticket_plan?.locked_at && Array.isArray(race.ticket_plan.tickets)) {
    return race.ticket_plan;
  }
  if (race.provisional) return { reason: '買い目未ロック' };
  // 標準は全レース案F（持ち主追加指示 2026-12-02）。★が無いレースは見送り（投資0）。旧方式は buildTicketsLegacy で比較用に残す。
  return buildTicketsF(race.entries ?? [], race.final_ticket_odds?.marks);
}

export function settleHistory(race, plan = getTicketPlan(race)) {
  const prices = race.final_ticket_odds;
  if (plan.reason === '見送り（★なし）') return { stake: 0, payout: 0, profit: 0, skipped: true, reason: plan.reason };
  if (plan.reason) return { reason: '精算不可（' + plan.reason + '）', missingOdds: !prices?.source };
  const finals = (race.bets_and_results ?? []).find((bet) => bet.settled && bet.finish_3);
  const finish = (prices?.finish ?? [finals?.finish_1, finals?.finish_2, finals?.finish_3]).map(number);
  if (finish.some((value) => !Number.isInteger(value) || value <= 0) || new Set(finish).size !== 3) {
    return { reason: race.provisional ? '結果未確定' : '精算不可（着順不足）' };
  }
  const winning = plan.tickets.filter(({ type, numbers }) => type === 'win' ? numbers[0] === finish[0] :
    type === 'place' ? finish.includes(numbers[0]) :
    type === 'umaren' ? numbers.every((value) => finish.slice(0, 2).includes(value)) :
    numbers.every((value) => finish.includes(value)));
  if (!prices?.source || winning.some(({ type, numbers }) => !(prices.values?.[key(type, numbers)] > 0))) {
    return { reason: '精算不可（オッズなし）' };
  }
  const stake = ticketTotal(plan.tickets);
  const payout = winning.reduce((sum, { type, numbers, amount }) => sum + Math.round(amount * prices.values[key(type, numbers)]), 0);
  return { stake, payout, profit: payout - stake };
}

// 表示用: 確定着順の上位3頭（馬番）。精算の計算には使わない。取得できなければ null。
export function finishOf(race) {
  const prices = race.final_ticket_odds;
  const finals = (race.bets_and_results ?? []).find((bet) => bet.settled && bet.finish_3);
  const raw = prices?.finish ?? [finals?.finish_1, finals?.finish_2, finals?.finish_3];
  const finish = raw.map(number);
  if (finish.length < 3 || finish.some((value) => !Number.isInteger(value) || value <= 0) || new Set(finish).size !== 3) {
    return null;
  }
  return finish;
}

// 金額の的中判定（案F精算の払戻の有無）。印（◎が何着か）とは別の要素として扱う。
// 戻り値: { hit: true|false|null, skipped: boolean }。見送り・未精算は hit=null。
export function stampFor(race) {
  const plan = getTicketPlan(race);
  if (plan.reason === '見送り（★なし）') return { hit: null, skipped: true };
  const s = settleHistory(race, plan);
  if (typeof s.stake !== 'number' || s.stake <= 0) return { hit: null, skipped: false };
  return { hit: s.payout > 0, skipped: false };
}

// 案Fでの累計（レース単位で重複を除き、精算できたレースだけを集計）。見送り・精算不可は件数を分けて返す。
export function ladderTotals(races) {
  const seen = new Set();
  const t = { n_races: 0, n_skipped: 0, n_unsettled: 0, total_stake: 0, total_payout: 0, n_hit: 0, net_profit: 0, roi_pct: null, hit_rate_pct: null };
  for (const race of races) {
    if (!race?.race_id || seen.has(race.race_id)) continue;
    seen.add(race.race_id);
    const plan = getTicketPlan(race);
    if (plan.reason === '見送り（★なし）') { t.n_skipped += 1; continue; }
    const s = settleHistory(race, plan);
    if (typeof s.stake !== 'number' || s.stake <= 0) { t.n_unsettled += 1; continue; }
    t.n_races += 1;
    t.total_stake += s.stake;
    t.total_payout += s.payout;
    if (s.payout > 0) t.n_hit += 1;
  }
  t.net_profit = t.total_payout - t.total_stake;
  t.roi_pct = t.total_stake ? Math.round((t.total_payout / t.total_stake) * 1000) / 10 : null;
  t.hit_rate_pct = t.n_races ? Math.round((t.n_hit / t.n_races) * 1000) / 10 : null;
  return t;
}

// 収支タブ用（決定 2026-12-02 項目10）: 案F基準で、推移・月別・券種別（買い目の組）・最大ドローダウンを再計算する。
// 見送り・未精算は含めない。払戻の計算式は settleHistory と同じ（金額 × 確定倍率、的中時のみ）。
export function ladderBreakdown(races) {
  const seen = new Set();
  const items = [];
  for (const race of races) {
    if (!race?.race_id || seen.has(race.race_id)) continue;
    seen.add(race.race_id);
    const plan = getTicketPlan(race);
    if (plan.reason) continue;
    const s = settleHistory(race, plan);
    if (typeof s.stake !== 'number' || s.stake <= 0) continue;
    const prices = race.final_ticket_odds ?? {};
    const finish = (prices.finish ?? []).map(number).slice(0, 3);
    const ent = race.entries ?? [];
    const archived = prices.marks ?? {};
    const markOf = (u) => {
      const e = ent.find((x) => Number(x.umaban) === u && x.mark);
      if (e) return e.mark;
      for (const m of Object.keys(archived)) if ((archived[m] ?? []).map(Number).includes(u)) return m;
      return String(u);
    };
    const tickets = plan.tickets.map((t) => {
      const won = t.type === 'wide' && t.numbers.every((u) => finish.includes(u));
      const mult = won ? prices.values?.[key(t.type, t.numbers)] : 0;
      return { label: `ワイド ${t.numbers.map(markOf).join('-')}`, stake: t.amount, payout: won ? Math.round(t.amount * (mult ?? 0)) : 0 };
    });
    items.push({ race_id: race.race_id, date: race.race_date ?? '', race_name: race.race_name ?? '', stake: s.stake, payout: s.payout, profit: s.profit, tickets });
  }
  items.sort((a, b) => (a.date === b.date ? (a.race_id < b.race_id ? -1 : 1) : (a.date < b.date ? -1 : 1)));
  let cum = 0, peak = 0, maxDd = 0;
  const chart_series = items.map((it) => {
    cum += it.profit;
    peak = Math.max(peak, cum);
    maxDd = Math.min(maxDd, cum - peak);
    return { date: it.date, race_name: it.race_name, cumulative_profit: cum };
  });
  const byMonth = {};
  for (const it of items) {
    const m = it.date.slice(0, 7);
    const g = (byMonth[m] = byMonth[m] ?? { month: m, n: 0, stake: 0, payout: 0 });
    g.n += 1; g.stake += it.stake; g.payout += it.payout;
  }
  const by_month = Object.values(byMonth).sort((a, b) => (a.month < b.month ? -1 : 1))
    .map((g) => ({ month: g.month, n: g.n, roi_pct: g.stake ? Math.round((g.payout / g.stake) * 1000) / 10 : null }));
  const byType = {};
  for (const it of items) for (const t of it.tickets) {
    const g = (byType[t.label] = byType[t.label] ?? { bet_type: t.label, n: 0, stake: 0, payout: 0 });
    g.n += 1; g.stake += t.stake; g.payout += t.payout;
  }
  const by_bet_type = Object.values(byType).sort((a, b) => (a.bet_type < b.bet_type ? -1 : 1))
    .map((g) => ({ bet_type: g.bet_type, n: g.n, stake: g.stake, payout: g.payout, roi_pct: g.stake ? Math.round((g.payout / g.stake) * 1000) / 10 : null }));
  return { chart_series, by_month, by_bet_type, max_drawdown: maxDd, n_races: items.length };
}
