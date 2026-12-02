import { useEffect, useState } from "react";
import { ladderTotals, ladderBreakdown } from "./ticketFormat";

const forecasts = Object.values(import.meta.glob('../provisional-*.json', { eager: true, import: 'default' }));

function mergeMonitorData(data, supplement, forecasts) {
  const timeline = data.timeline?.races ?? [];
  const results = data.results ?? [];
  const recordedResults = new Map(results.map((race) => [race.race_id, race]));
  const settlements = supplement?.retrospective_settlement ?? {};
  const history = supplement?.races ?? [];
  const locked = new Map(forecasts.flatMap((file) => file?.races ?? []).map((race) => [race.race_id, race]));
  const merge = (rows, extra) => {
    const byId = new Map(rows.map((race) => [race.race_id, race]));
    for (const race of extra) if (!byId.has(race.race_id)) byId.set(race.race_id, race);
    return Array.from(byId.values(), (race) => {
      const forecast = locked.get(race.race_id);
      const result = recordedResults.get(race.race_id);
      return {
        ...race,
        ...(result && { entries: result.entries, bets_and_results: result.bets_and_results }),
        ...(forecast && { entries: forecast.entries, provisional: true, ticket_plan: forecast.ticket_plan }),
        final_ticket_odds: settlements[race.race_id] ?? result?.final_ticket_odds ?? race.final_ticket_odds,
      };
    });
  };
  const finishedIds = new Set(results.map((race) => race.race_id));
  const upcoming = Array.from(locked.values()).filter((race) => !finishedIds.has(race.race_id));
  const mergedResults = merge(results, history);
  // ヘッダー・収支の累計は案F（全レース再精算）で統一する。旧方式の値は legacy として併記（上書きで消さない）。
  const t = ladderTotals(mergedResults);
  const bd = ladderBreakdown(mergedResults);
  const hud = data.hud ?? {};
  const bank = data.bankroll ?? {};
  return {
    ...data,
    timeline: { ...data.timeline, races: merge(timeline, [...history, ...upcoming]) },
    picks: merge(data.picks ?? [], upcoming),
    results: mergedResults,
    hud: { ...hud, total_profit: t.net_profit, roi_pct: t.roi_pct, legacy_total_profit: hud.total_profit ?? null, legacy_roi_pct: hud.roi_pct ?? null, ladder_n_races: t.n_races },
    bankroll: { ...bank, total_stake: t.total_stake, total_payout: t.total_payout, net_profit: t.net_profit, roi_pct: t.roi_pct, hit_rate_pct: t.hit_rate_pct, n_races: t.n_races, n_skipped: t.n_skipped,
      chart_series: bd.chart_series, by_month: bd.by_month, by_bet_type: bd.by_bet_type, max_drawdown: bd.max_drawdown,
      legacy: { total_stake: bank.total_stake ?? null, total_payout: bank.total_payout ?? null, net_profit: bank.net_profit ?? null, roi_pct: bank.roi_pct ?? null, n_races: bank.n_races ?? null,
        by_month: bank.by_month ?? null, by_bet_type: bank.by_bet_type ?? null, chart_series: bank.chart_series ?? null } },
  };
}

function optionalJson(file) {
  return fetch('./' + file, { cache: 'no-store' })
    .then((response) => response.ok ? response.json() : null)
    .catch(() => null);
}

export function useDashboardData() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    Promise.all([
      fetch('./dashboard_data.json', { cache: 'no-store' }).then((response) => {
        if (!response.ok) throw new Error('dashboard_data.json HTTP ' + response.status);
        return response.json();
      }),
      optionalJson('historical_supplement.json'),
    ])
      .then(([base, supplement]) => setData(mergeMonitorData(base, supplement, forecasts)))
      .catch((err) => setError(err.message));
  }, []);
  return { data, error };
}
