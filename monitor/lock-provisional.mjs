import { readFileSync, writeFileSync } from 'node:fs';
import { basename } from 'node:path';
import { buildTicketsF as buildTickets, ticketTotal } from './src/lib/ticketFormat.js';

const [input, output] = process.argv.slice(2);
if (!input || !output) throw new Error('Usage: node monitor/lock-provisional.mjs <input.json> <monitor/src/provisional-YYYY-MM-DD.json>');
const { races } = JSON.parse(readFileSync(input, 'utf8'));
const date = basename(output).match(/^provisional-(2026-12-0[56])\.json$/)?.[1];
if (!date || !Array.isArray(races) || races.length !== (date.endsWith('05') ? 2 : 1)) {
  throw new Error('The daily lock must contain all races for December 5 or 6');
}
const lockedAt = new Date().toISOString();
const lockTime = Date.parse(lockedAt);
const ids = new Set();
const locked = races.map((race) => {
  const start = /(?:Z|[+-]\d{2}:\d{2})$/.test(race.post_time) ? race.post_time : race.post_time + '+09:00';
  if (!race.race_id || ids.has(race.race_id) || race.race_date !== date || !(lockTime < Date.parse(start))) {
    throw new Error('Race ID, date, and future post time required: ' + race.race_id);
  }
  ids.add(race.race_id);
  const marked = race.entries.filter((entry) => ['◎', '○', '▲', '★', '△'].includes(entry.mark));
  if (marked.length !== 5 || new Set(marked.map((entry) => entry.mark)).size !== 5) {
    throw new Error('Exactly one of each official mark is required: ' + race.race_id);
  }
  const plan = buildTickets(race.entries);
  if (plan.reason || ticketTotal(plan.tickets) !== 10000) throw new Error('Invalid ticket plan: ' + race.race_id);
  return { ...race, provisional: true, ticket_plan: { locked_at: lockedAt, tickets: plan.tickets } };
});
writeFileSync(output, JSON.stringify({ races: locked }, null, 2) + '\n', { flag: 'wx' });
