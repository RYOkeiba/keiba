import { useEffect, useState } from "react";

// 過去レースの補完データ(data/races/に記録の無い分)。表示層のみに存在し、予測システム側
// (race_db.py / export_monitor_data.py / data/races/)には一切触れない。出典は各レースの
// notes に明記済み(持ち主指示・部門記録、2026-12-01提供)。取得に失敗しても本体表示は続行する。
function mergeHistoricalSupplement(data, supplement) {
  if (!supplement || !Array.isArray(supplement.races)) return data;
  const existingIds = new Set((data.timeline?.races || []).map((r) => r.race_id));
  const extra = supplement.races.filter((r) => !existingIds.has(r.race_id));
  const settlements = supplement.retrospective_settlement ?? {};
  return {
    ...data,
    timeline: { ...data.timeline, races: [...(data.timeline?.races || []), ...extra] },
    results: [...(data.results || []), ...extra].map((race) => ({
      ...race,
      final_ticket_odds: settlements[race.race_id] ?? race.final_ticket_odds,
    })),
  };
}

export function useDashboardData() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    Promise.all([
      fetch("./dashboard_data.json", { cache: "no-store" }).then((res) => {
        if (!res.ok) throw new Error(`dashboard_data.json HTTP ${res.status}`);
        return res.json();
      }),
      fetch("./historical_supplement.json", { cache: "no-store" })
        .then((res) => (res.ok ? res.json() : null))
        .catch(() => null),
    ])
      .then(([base, supplement]) => setData(mergeHistoricalSupplement(base, supplement)))
      .catch((err) => setError(err.message));
  }, []);

  return { data, error };
}
