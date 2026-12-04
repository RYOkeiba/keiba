import assert from "node:assert/strict";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import {
  fetchEvolutionHistory, MAX_HISTORY_BYTES, normalizeEvolutionHistory,
} from "../src/lib/evolutionHistory.js";

const envelope = (records) => ({ schema: 1, production_promotion: false, records });
const held = {
  stream_id: "LOCAL", generation: 1, candidate_id: "shadow-01",
  policy_id: "unit02-market-paired-v1", run_id: "47285414032.1",
  source_commit: "a".repeat(40), evaluated_at: "2026-12-04T06:58:05Z",
  status: "held", reason: "no_registered_prestart_feature_snapshot", n_races: 0,
  candidate_log_loss: null, market_log_loss: null, mean_paired_difference: null,
  confidence_interval_95: null, paper_stake_yen: null, paper_payout_yen: null,
};
const scored = {
  ...held, generation: 2, status: "candidate", reason: "mean_and_ci_below_market",
  n_races: 101, candidate_log_loss: 1.2, market_log_loss: 1.3,
  mean_paired_difference: -0.1, confidence_interval_95: [-0.15, -0.05],
  paper_stake_yen: 5000, paper_payout_yen: 4200,
  private_debug: "</strong><script>alert(1)</script>",
};
const other = { ...scored, stream_id: "JRA", paper_stake_yen: 5000, paper_payout_yen: 0 };

assert.deepEqual(normalizeEvolutionHistory(null), { state: "unavailable", rows: [], rejected: 0 });
assert.equal(normalizeEvolutionHistory(envelope([])).state, "empty");
assert.equal(normalizeEvolutionHistory({ ...envelope([scored]), production_promotion: true }).state, "invalid");
assert.equal(normalizeEvolutionHistory({ ...envelope([scored]), schema: 2 }).state, "invalid");
assert.equal(normalizeEvolutionHistory(envelope(Array(251).fill(scored))).state, "invalid");
const both = normalizeEvolutionHistory(envelope([scored, other, held]));
assert.deepEqual(both.rows.map((r) => [r.stream_id, r.generation, r.paper_roi_pct]), [
  ["JRA", 2, 0], ["LOCAL", 1, null], ["LOCAL", 2, 84],
]);
assert.ok(!("private_debug" in both.rows[2]));
assert.equal(normalizeEvolutionHistory(envelope([{ ...held, paper_stake_yen: 0, paper_payout_yen: 0 }])).rows[0].paper_roi_pct, null);

const invalid = [
  { ...scored, n_races: 100 },
  { ...scored, generation: -1 },
  { ...scored, candidate_id: "<img src=x onerror=alert(1)>" },
  { ...scored, candidate_id: "javascript:alert(1)" },
  { ...scored, stream_id: "COMBINED" },
  { ...scored, run_id: "../bad" },
  { ...scored, source_commit: "unknown" },
  { ...scored, evaluated_at: "2026-02-30T06:58:05Z" },
  { ...scored, status: { valueOf: null, toString: null } },
  { ...scored, confidence_interval_95: [-0.2, 0.01] },
  { ...scored, candidate_log_loss: "1.2" },
  { ...scored, candidate_log_loss: Infinity },
  { ...scored, mean_paired_difference: 0 },
  { ...scored, production_promotion: true },
  { ...scored, paper_stake_yen: null },
  { ...scored, paper_payout_yen: -1 },
  { ...held, market_log_loss: 0 },
  { ...held, paper_stake_yen: 0, paper_payout_yen: 1 },
];
for (const item of invalid) assert.equal(normalizeEvolutionHistory(envelope([item])).state, "invalid");
assert.deepEqual(normalizeEvolutionHistory(envelope([scored, scored])), { state: "invalid", rows: [], rejected: 2 });
assert.equal(normalizeEvolutionHistory(envelope([...invalid, held])).rows.length, 1);
assert.equal((await fetchEvolutionHistory(undefined, async (url, options) => {
  assert.equal(url, "./evolution_history.json");
  assert.equal(options.credentials, "omit");
  assert.equal(options.redirect, "error");
  return Response.json(envelope([scored]));
})).state, "ready");
assert.equal((await fetchEvolutionHistory(undefined, async () => new Response("not found", { status: 404 }))).state, "unavailable");
assert.equal((await fetchEvolutionHistory(undefined, async () => new Response("<html>"))).state, "invalid");
assert.equal((await fetchEvolutionHistory(undefined, async () => new Response(" ".repeat(MAX_HISTORY_BYTES + 1)))).state, "invalid");

const vite = await createServer({ server: { middlewareMode: true, hmr: false }, appType: "custom" });
try {
  const { EvolutionHistoryPanel } = await vite.ssrLoadModule("/src/views/EvolutionHistory.jsx");
  const markup = (history) => renderToStaticMarkup(React.createElement(EvolutionHistoryPanel, { history }));
  const html = markup(both);
  for (const label of ["市場の損失", "1.3000", "1.2000", "84.0%", "0.0%", "保留", "本番昇格はT-026で保留", "長期目標"]) {
    assert.ok(html.includes(label), label);
  }
  assert.ok(markup(normalizeEvolutionHistory(null)).includes("世代評価データ未確認"));
  const bypass = { ...both.rows[2], candidate_id: '<script>alert("fixture")</script>' };
  const escaped = markup({ state: "ready", rows: [bypass], rejected: 0 });
  assert.match(escaped, /&lt;script&gt;alert/);
  assert.doesNotMatch(escaped, /<script[ >]/);
} finally {
  await vite.close();
}

console.log("evolution_history_selftest: contract, safety, and render PASS");
