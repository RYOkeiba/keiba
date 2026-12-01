import { useEffect, useState } from "react";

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
  return {
    ...data,
    timeline: { ...data.timeline, races: merge(timeline, [...history, ...upcoming]) },
    picks: merge(data.picks ?? [], upcoming),
    results: merge(results, history),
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
