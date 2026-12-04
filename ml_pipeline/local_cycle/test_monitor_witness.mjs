import assert from "node:assert/strict";
import { mergeMonitorData, settledGateMissing } from "../../monitor/src/lib/data.js";

const receipt = {
  source: "github_api_commit", commit: "a".repeat(40), parent: "b".repeat(40),
  recorded_at: "2026-12-04T17:50:01+09:00", run_started_at: "2026-12-04T17:49:45+09:00", run_id: "101",
  run_attempt: "1", plan_sha256: "c".repeat(64),
  server_attribution: {author:"github-actions[bot]", committer:"web-flow", verification:"valid",
    path:"monitor/public/local_races.json", blob:"d".repeat(40)},
};
const plan = { locked_at: "2026-12-04T17:50:00+09:00",
  tickets: [ { type: "wide", numbers: [1,2], amount: 3000 } ], actions: { run_id:"101", run_attempt:"1" } };
const row = { stream_id: "LOCAL", race_id: "synthetic-local-action", post_time: "2026-12-04T18:20:00+09:00",
  final_status: "確定", official_result_id: "race-result-fixture", lock_verification:"verified", lock_receipt:receipt,
  ticket_plan:plan,
  entries:[{horse_number:1,mark:"◎"},{horse_number:2,mark:"○"},{horse_number:3,mark:"▲"},{horse_number:4,mark:"★"}],
  final_ticket_odds: { finish:[1,2,3], values: { "wide:1-2":3 } } };
const manifest = {version:1, races: {[row.race_id]: {post_time:row.post_time,lock_receipt:receipt,ticket_plan:plan}}};
assert(settledGateMissing(row).includes("発走前ロックの証跡なし"));
assert.deepEqual(settledGateMissing(row,manifest),[]);
const forged = {...receipt, server_attribution: {...receipt.server_attribution, committer:"look-alike"}};
assert(settledGateMissing({...row, lock_receipt:forged}, {
  version:1,races:{[row.race_id]:{...manifest.races[row.race_id],lock_receipt:forged}}
}).includes("発走前ロックの証跡なし"));
assert(settledGateMissing({...row, ticket_plan:{...plan, locked_at:"2026-12-04T17:52:00+09:00"}},manifest).length);
assert(settledGateMissing({...row, stream_id:"JRA"},manifest).length);
assert(settledGateMissing({...row, actual_post_time:"2026-12-04T17:50:00+09:00"},manifest).length);
assert(settledGateMissing({...row, post_time:"2026-12-04T19:30:00+09:00"},manifest).length);
const base = { timeline:{races:[]}, picks:[], results:[], bankroll:{}, hud:{} };
const a = mergeMonitorData(base,{},[],{races:[row]});
const b = mergeMonitorData(base,{},[],{races:[row]},manifest);
assert.equal(a.streams.LOCAL.ledger[0].status,"unverifiable");
assert.equal(b.streams.LOCAL.ledger[0].status,"settled");
assert.deepEqual(a.streams.JRA,b.streams.JRA);
console.log("LOCAL Actions witness tests passed; no ledger-only trust; JRA unchanged.");
