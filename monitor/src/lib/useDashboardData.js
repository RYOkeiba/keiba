import { useEffect, useState } from "react";

export function useDashboardData() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    fetch("./dashboard_data.json", { cache: "no-store" })
      .then((res) => {
        if (!res.ok) throw new Error(`dashboard_data.json HTTP ${res.status}`);
        return res.json();
      })
      .then(setData)
      .catch((err) => setError(err.message));
  }, []);

  return { data, error };
}
