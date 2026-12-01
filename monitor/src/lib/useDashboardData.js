import { useEffect, useState } from "react";

const provisionalFiles = ['provisional-2026-12-05.json', 'provisional-2026-12-06.json'];

function mergeMonitorData(data, supplement, forecasts) {
  const timeline = data.timeline?.races ?? [];
  const results = data.results ?? [];
  const settlements = supplement?.retrospective_settlement ?? {};
  const history = supplement?.races ?? [];
  const locked = new Map(forecasts.flatMap((file) => file?.races ?? []).map((race) => [race.race_id, race]));
  const merge = (rows, extra) => {
    const byId = new Map(rows.map((race) => [race.race_id, race]));
    for (const race of extra) if (!byId.has(race.race_id)) byId.set(race.race_id, race);
    return Array.from(byId.values(), (race) => {
      const forecast = locked.get(race.race_id);
      return {
        ...race,
        ...(forecast && { entries: forecast.entries, provisional: true, ticket_plan: forecast.ticket_plan }),
        final_ticket_odds: settlements[race.race_id] ?? race.final_ticket_odds,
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
      ...provisionalFiles.map(optionalJson),
    ])
      .then(([base, supplement, ...forecasts]) => setData(mergeMonitorData(base, supplement, forecasts)))
      .catch((err) => setError(err.message));
  }, []);
  return { data, error };
}
