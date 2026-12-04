import { useEffect, useState } from "react";
import { mergeMonitorData } from "./data.js";

const forecasts = Object.values(import.meta.glob("../provisional-*.json", { eager: true, import: "default" }));

function optionalJson(file) {
  return fetch("./" + file, { cache: "no-store" })
    .then((response) => (response.ok ? response.json() : null))
    .catch(() => null);
}

export function useDashboardData() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    Promise.all([
      fetch("./dashboard_data.json", { cache: "no-store" }).then((response) => {
        if (!response.ok) throw new Error("dashboard_data.json HTTP " + response.status);
        return response.json();
      }),
      optionalJson("historical_supplement.json"),
      optionalJson("local_races.json"),
      optionalJson("local_cycle_receipts_validated.json"),
    ])
      .then(([base, supplement, local, localCycleReceipts]) => setData({ ...mergeMonitorData(base, supplement, forecasts, local, localCycleReceipts), fetched_at: new Date().toISOString() }))
      .catch((err) => setError(err.message));
  }, []);
  return { data, error };
}

