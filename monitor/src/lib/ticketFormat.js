// Historical simulations and newly locked previews use the same ticket-format allocation.
const number = (value) => Number(String(value).match(/^\s*(\d+)/)?.[1]);
const key = (type, numbers) => type + ':' + [...numbers].sort((a, b) => a - b).join('-');

export function buildTickets(entries, archivedMarks) {
  const pick = (mark) => (archivedMarks?.[mark] ?? entries.filter((entry) => entry.mark === mark).map((entry) => entry.umaban)).map(number);
  const [win, second, third] = ['◎', '○', '▲'].map(pick);
  const star = pick('★')[0];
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
    // 持ち主指示 2026-12-02: ◎は単勝→複勝、★も複勝。★がいれば ◎1,000＋★500（合計は従来の単勝1,500と同額）
    ...(star === undefined ? [{ type: 'place', numbers: [axis], amount: 1500 }]
      : [{ type: 'place', numbers: [axis], amount: 1000 }, { type: 'place', numbers: [star], amount: 500 }]),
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
  return buildTickets(race.entries ?? [], race.final_ticket_odds?.marks);
}

export function settleHistory(race, plan = getTicketPlan(race)) {
  const prices = race.final_ticket_odds;
  if (plan.reason) return { reason: '精算不可（' + plan.reason + '）', missingOdds: !prices?.source };
  const finals = (race.bets_and_results ?? []).find((bet) => bet.settled && bet.finish_3);
  const finish = (prices?.finish ?? [finals?.finish_1, finals?.finish_2, finals?.finish_3]).map(number);
  if (finish.some((value) => !Number.isInteger(value) || value <= 0) || new Set(finish).size !== 3) {
    return { reason: race.provisional ? '結果未確定' : '精算不可（着順不足）' };
  }
  const winning = plan.tickets.filter(({ type, numbers }) => type === 'win' ? numbers[0] === finish[0] :
    type === 'place' ? finish.includes(numbers[0]) :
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
