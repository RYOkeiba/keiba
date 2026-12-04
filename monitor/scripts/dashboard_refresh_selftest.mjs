import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { createDashboardLoader, startVisibleRefresh } from "../src/lib/dashboardRefresh.js";

const base = { timeline: { races: [] }, picks: [], results: [], generated_at: "2026-12-04T03:00:00Z" };
const local = { races: [{ race_id: "jp-test-local" }] };
const heartbeat = { finished_at: "2026-12-04T09:40:00Z", result: "success" };
const receipts = { version: 1, races: {} };
const body = Object.assign(Object.create(null), {
  "dashboard_data.json": JSON.stringify(base),
  "historical_supplement.json": null,
  "local_races.json": JSON.stringify(local),
  "local_cycle_receipts_validated.json": JSON.stringify(receipts),
  "local_ledger_provenance.json": null,
  "local_cycle_heartbeat.json": JSON.stringify(heartbeat),
});
const fingerprint = (value) => createHash("sha256").update(value).digest("hex");
const manifest = {
  schema_version: 1, ledger_file: "local_races.json", ledger_sha256: fingerprint(body["local_races.json"]),
  ledger_blob_sha: "f".repeat(40), ledger_source_commit: "b".repeat(40), source_commit: "c".repeat(40),
  local_cycle_run_id: "44", local_cycle_run_attempt: "1",
  deploy_run_id: "55", deploy_run_attempt: "1", bundle_prepared_at: "2026-12-04T09:44:00Z",
  receipts_sha256: fingerprint(body["local_cycle_receipts_validated.json"]),
  heartbeat_sha256: fingerprint(body["local_cycle_heartbeat.json"]),
};
const manifestPath = "local_ledger_provenance.json";
const loadSignal = () => new AbortController().signal;
const HTML_FALLBACK = Symbol("same-origin SPA shell");
let merges = 0;
let fakeNow = Date.parse("2026-12-04T09:45:00Z");
const fetcher = async (url, options) => {
  assert.ok(url.startsWith("./"));
  assert.equal(options.headers.Accept, "application/json");
  assert.equal(options.cache, "no-store");
  assert.equal(options.credentials, "omit");
  assert.equal(options.redirect, "error");
  if (options.signal.aborted) throw options.signal.reason;
  const doc = body[url.slice(2)];
  if (doc === null) return new Response(null, { status: 404 });
  if (doc === HTML_FALLBACK) return new Response("<!doctype html><html><title>SPA shell</title></html>", {
    headers: { "Content-Type": "text/html; charset=utf-8" },
  });
  if (typeof doc === "number") return new Response(null, { status: doc });
  assert.equal(typeof doc, "string");
  return new Response(doc);
};
const load = createDashboardLoader({
  fetcher, now: () => fakeNow, merge: (...args) => ({ args, seq: ++merges }),
});
body[manifestPath] = HTML_FALLBACK;
const start = await load(loadSignal());
assert.equal(start.publication.status, "unverified");
assert.equal(start.data.args[1], null);
assert.deepEqual(start.data.args[2], local);
assert.deepEqual(start.cycle, { finished_at: heartbeat.finished_at });
assert.equal(start.data.fetched_at, "2026-12-04T09:45:00.000Z");
body[manifestPath] = JSON.stringify(manifest);
fakeNow += 60_000;
const firstVerified = await load(loadSignal());
assert.equal(firstVerified.publication.status, "verified");
assert.equal(firstVerified.publication.ledger_source_commit, manifest.ledger_source_commit);
assert.equal(firstVerified.data, start.data, "unchanged bytes must preserve object identity and fetch mark");
assert.equal(merges, 1);
const same = await load(loadSignal());
assert.equal(same.data, firstVerified.data);
assert.equal(same.publication, firstVerified.publication);

// A same-origin HTML fallback is absence, not a new snapshot; previously present must stay stale.
body[manifestPath] = HTML_FALLBACK;
await assert.rejects(load(loadSignal()), /未着/);
body[manifestPath] = JSON.stringify(manifest);

// Transient resources, mixed release bytes, and rollback must not touch last good merge.
body["dashboard_data.json"] = HTML_FALLBACK;
await assert.rejects(load(loadSignal()), SyntaxError);
body["dashboard_data.json"] = 503;
await assert.rejects(load(loadSignal()), /HTTP 503/);
body["dashboard_data.json"] = JSON.stringify(base);
body["local_races.json"] = null;
await assert.rejects(load(loadSignal()), /未着/);
body["local_races.json"] = JSON.stringify({ races: [] });
await assert.rejects(load(loadSignal()), /台帳と公開証跡が不一致/);
body["local_races.json"] = JSON.stringify(local);
body["local_cycle_receipts_validated.json"] = JSON.stringify({ version: 1, races: { different: {} } });
await assert.rejects(load(loadSignal()), /検証証跡が公開記録と不一致/);
body["local_cycle_receipts_validated.json"] = JSON.stringify(receipts);
body["local_cycle_heartbeat.json"] = JSON.stringify({ ...heartbeat, finished_at: "2026-12-04T09:41:00Z" });
await assert.rejects(load(loadSignal()), /実行記録が公開証跡と不一致/);
body["local_cycle_heartbeat.json"] = JSON.stringify(heartbeat);
body[manifestPath] = JSON.stringify({ ...manifest, deploy_run_id: "54", bundle_prepared_at: "2026-12-04T09:43:00Z" });
await assert.rejects(load(loadSignal()), /古い公開データ/);
body[manifestPath] = JSON.stringify({ ...manifest, ledger_file: "../bad" });
await assert.rejects(load(loadSignal()), /公開証跡が不正/);
body[manifestPath] = JSON.stringify(manifest);
assert.equal((await load(loadSignal())).data, start.data);
assert.equal(merges, 1);

body["local_races.json"] = JSON.stringify({ races: [{ race_id: "replacement" }] });
body[manifestPath] = JSON.stringify({
  ...manifest, ledger_sha256: fingerprint(body["local_races.json"]), deploy_run_id: "56",
  bundle_prepared_at: "2026-12-04T09:46:00Z",
});
const next = await load(loadSignal());
assert.notEqual(next.data, start.data);
assert.equal(next.data.args[2].races[0].race_id, "replacement");
assert.equal(next.data.fetched_at, "2026-12-04T09:46:00.000Z");
assert.equal(merges, 2);
const preAborted = new AbortController();
preAborted.abort();
await assert.rejects(load(preAborted.signal), { name: "AbortError" });
const blank = createDashboardLoader({ fetcher, merge: () => ({}) });
body[manifestPath] = null;
body["local_races.json"] = null;
assert.equal((await blank(loadSignal())).publication.status, "not_published");

// Fake scheduler: bounded polling/focus, hidden pause, timeout, no overlap, teardown.
class FakeEvents extends EventTarget {
  visibilityState = "visible";
  fire(event) { this.dispatchEvent(new Event(event)); }
}
const doc = new FakeEvents(), win = new FakeEvents();
let tick = 0;
let serial = 0;
const timers = new Map();
const requests = [];
const results = [];
const errors = [];
const flush = () => new Promise((resolve) => setImmediate(resolve));
function advance(ms) {
  tick += ms;
  for (const [key, task] of [...timers]) {
    if (timers.has(key) && task.due <= tick) {
      timers.delete(key);
      task.fn();
    }
  }
}
const stop = startVisibleRefresh({
  doc, win, intervalMs: 60, timeoutMs: 15, focusGuardMs: 3, clock: () => tick,
  setTimer: (fn, delay) => { timers.set(++serial, { due: tick + delay, fn }); return serial; },
  clearTimer: (key) => timers.delete(key),
  load: (signal) => new Promise((resolve, reject) => {
    requests.push({ resolve, signal });
    signal.addEventListener("abort", () => reject(signal.reason), { once: true });
  }),
  onSuccess: (row) => results.push(row),
  onError: (err) => errors.push(err.message),
});
await flush();
assert.equal(requests.length, 1);
win.fire("focus");
doc.fire("visibilitychange");
assert.equal(requests.length, 1, "in-flight checks coalesce");
requests[0].resolve("healthy");
await flush();
advance(59);
await flush();
assert.equal(requests.length, 1);
advance(1);
await flush();
assert.equal(requests.length, 2);
advance(15);
await flush();
assert.deepEqual(errors, ["取得がタイムアウトしました"]);
assert.equal(requests[1].signal.aborted, true);
doc.visibilityState = "hidden";
doc.fire("visibilitychange");
advance(200);
win.fire("focus");
await flush();
assert.equal(requests.length, 2);
doc.visibilityState = "visible";
doc.fire("visibilitychange");
win.fire("focus");
await flush();
assert.equal(requests.length, 3);
requests[2].resolve("recovered");
await flush();
assert.deepEqual(results, ["healthy", "recovered"]);
advance(3);
win.fire("focus");
await flush();
assert.equal(requests.length, 4);
stop();
requests[3].resolve("discarded");
advance(600);
doc.fire("visibilitychange");
win.fire("focus");
await flush();
assert.equal(requests[3].signal.aborted, true);
assert.equal(requests.length, 4);
assert.equal(timers.size, 0);
assert.deepEqual(results, ["healthy", "recovered"]);
assert.equal(errors.length, 1);

console.log("dashboard_refresh_selftest: poll/hidden/focus/abort/stale/coherent snapshot/reuse PASS");
