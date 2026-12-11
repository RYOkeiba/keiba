import { useEffect, useState } from "react";
import { mergeMonitorData } from "./data.js";
import { createDashboardLoader, startVisibleRefresh } from "./dashboardRefresh.js";

const forecasts = Object.values(import.meta.glob("../provisional-*.json", { eager: true, import: "default" }));
const initial = { data: null, error: null, checkedAt: null, publication: null, cycle: null };

export function useDashboardData() {
  const [snapshot, setSnapshot] = useState(initial);
  useEffect(() => {
    const load = createDashboardLoader({
      merge: (base, supplement, local, localCycleReceipts) =>
        mergeMonitorData(base, supplement, forecasts, local, localCycleReceipts),
    });
    return startVisibleRefresh({
      load,
      onSuccess: (next) => setSnapshot({ ...next, error: null, checkedAt: new Date().toISOString() }),
      onError: (err) => {
        const error = err instanceof Error ? err.message : "取得できませんでした";
        setSnapshot((last) => last.error === error ? last : { ...last, error });
      },
    });
  }, []);
  return snapshot;
}
