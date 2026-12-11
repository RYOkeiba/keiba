export const MAX_HISTORY_BYTES = 256 * 1024;
const MAX_RECORDS = 250;
const POLICY = "unit02-market-paired-v1";
const reasonsByStatus = {
  held: new Set(["fewer_than_101_unused_races", "no_registered_prestart_feature_snapshot"]),
  candidate: new Set(["mean_and_ci_below_market"]),
  rejected: new Set(["market_or_uncertainty_gate_failed"]),
};
const token = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$/;
const validId = (s) => typeof s === "string" && token.test(s);
const finite = Number.isFinite;
const amount = (n) => Number.isSafeInteger(n) && n >= 0;
const time = (s) => typeof s === "string" &&
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{3})?Z$/.test(s) &&
  Number.isFinite(Date.parse(s)) && new Date(s).toISOString().replace(".000Z", "Z") === s.replace(".000Z", "Z");

function validate(row) {
  if (!row || typeof row !== "object" || Array.isArray(row)) return null;
  const {
    stream_id, generation, candidate_id, policy_id, run_id, source_commit, evaluated_at,
    status, reason, n_races, candidate_log_loss, market_log_loss, mean_paired_difference,
    confidence_interval_95, paper_stake_yen, paper_payout_yen,
  } = row;
  if (!["JRA", "LOCAL"].includes(stream_id) || !amount(generation) || !validId(candidate_id) ||
      policy_id !== POLICY || typeof run_id !== "string" || !/^[1-9]\d{0,19}\.[1-9]\d{0,5}$/.test(run_id) ||
      typeof source_commit !== "string" || !/^[0-9a-f]{40}$/.test(source_commit) ||
      !time(evaluated_at) || typeof status !== "string" || !Object.hasOwn(reasonsByStatus, status) ||
      !reasonsByStatus[status].has(reason) || !amount(n_races) ||
      (row.production_promotion !== undefined && row.production_promotion !== false)) return null;

  const paired = [candidate_log_loss, market_log_loss, mean_paired_difference, confidence_interval_95];
  if (status === "held") {
    if (paired.some((v) => v !== null)) return null;
  } else {
    if (n_races < 101 || ![candidate_log_loss, market_log_loss, mean_paired_difference].every(finite) ||
        candidate_log_loss < 0 || market_log_loss < 0 || !Array.isArray(confidence_interval_95) ||
        confidence_interval_95.length !== 2 || !confidence_interval_95.every(finite) ||
        !(confidence_interval_95[0] <= mean_paired_difference && mean_paired_difference <= confidence_interval_95[1]) ||
        Math.abs(candidate_log_loss - market_log_loss - mean_paired_difference) > 1e-8 ||
        (status === "candidate") !== (mean_paired_difference < 0 && confidence_interval_95[1] < 0)) return null;
  }
  if (!(paper_stake_yen === null && paper_payout_yen === null) &&
      !(amount(paper_stake_yen) && amount(paper_payout_yen) && (paper_stake_yen > 0 || paper_payout_yen === 0))) return null;

  return {
    key: [stream_id, policy_id, generation, candidate_id].join(":"),
    stream_id, generation, candidate_id, policy_id, run_id, source_commit, evaluated_at,
    status, reason, n_races, candidate_log_loss, market_log_loss, mean_paired_difference,
    confidence_interval_95: confidence_interval_95?.slice() ?? null,
    paper_stake_yen, paper_payout_yen,
    paper_roi_pct: paper_stake_yen > 0 ? paper_payout_yen / paper_stake_yen * 100 : null,
  };
}

export function normalizeEvolutionHistory(summary) {
  if (summary == null) return { state: "unavailable", rows: [], rejected: 0 };
  if (summary.schema !== 1 || summary.production_promotion !== false ||
      !Array.isArray(summary.records) || summary.records.length > MAX_RECORDS) {
    return { state: "invalid", rows: [], rejected: 0 };
  }
  const byKey = new Map();
  let rejected = 0;
  for (const item of summary.records) {
    const row = validate(item);
    if (!row) {
      rejected++;
    } else if (byKey.has(row.key)) {
      if (byKey.get(row.key)) rejected++;
      byKey.set(row.key, null);
      rejected++;
    } else {
      byKey.set(row.key, row);
    }
  }
  const rows = [...byKey.values()].filter(Boolean).sort((a, b) =>
    (a.stream_id < b.stream_id ? -1 : a.stream_id > b.stream_id ? 1 : 0) ||
    a.generation - b.generation || (a.candidate_id < b.candidate_id ? -1 : a.candidate_id > b.candidate_id ? 1 : 0));
  return { state: rows.length ? "ready" : rejected ? "invalid" : "empty", rows, rejected };
}

export async function fetchEvolutionHistory(signal, fetcher = fetch) {
  try {
    const response = await fetcher("./evolution_history.json", { cache: "no-store", credentials: "omit", redirect: "error", signal });
    if (!response.ok || !response.body) return normalizeEvolutionHistory(null);
    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8", { fatal: true });
    let size = 0;
    let body = "";
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > MAX_HISTORY_BYTES) {
          await reader.cancel();
          return normalizeEvolutionHistory(false);
        }
        body += decoder.decode(value, { stream: true });
      }
      body += decoder.decode();
    } finally {
      reader.releaseLock();
    }
    try {
      return normalizeEvolutionHistory(JSON.parse(body));
    } catch {
      return normalizeEvolutionHistory(false);
    }
  } catch {
    return normalizeEvolutionHistory(null);
  }
}
