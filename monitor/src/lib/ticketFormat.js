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
  const star = pick('★');
  const last = [...star, ...pick('△')];
  const marked = [...win, ...second, ...third, ...last];
  if ([win, second, third].some((picks) => picks.length !== 1) || last.length === 0 ||
      marked.some((value) => !Number.isInteger(value) || value <= 0) || new Set(marked).size !== marked.length) {
    return { reason: '公式印不足' };
  }
  // トリガミ回避の固定配分（持ち主指摘 2026-12-02「当たってもトリガミ」）。バックテスト SAFE_100（Σ(1/推定オッズ)≤1 のダッチング）は
  // 金額の約8割が◎複勝になるため、◎複勝を厚くして単一の的中でも元本を超えやすくする。全頭のオッズを持つ予想ロック時は
  // ml_pipeline/betting/plan_builder.py が作る ticket_plan（locked_at つき）が優先される。この固定配分は、オッズが無い遡及表示用。
  // 合計 10,000円: ◎複勝7,000(★なしは7,500) / ★複勝500 / ワイド◎○1,000 / 馬連◎○1,000 / 三連複◎○▲500。
  const axis = win[0];
  return { tickets: [
    { type: 'place', numbers: [axis], amount: star.length ? 7000 : 7500 },
    ...(star.length ? [{ type: 'place', numbers: [star[0]], amount: 500 }] : []),
    { type: 'wide', numbers: [axis, second[0]], amount: 1000 },
    { type: 'umaren', numbers: [axis, second[0]], amount: 1000 },
    { type: 'trio', numbers: [axis, second[0], third[0]], amount: 500 },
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
