// I1 回帰テスト: (stream_id, race_id) 結合境界の検証（合成データ、実データ0件）。
// 実行: node monitor/scripts/merge_data_selftest.mjs
import { mergeMonitorData } from "../src/lib/mergeData.js";

let failures = 0;
const check = (name, cond) => {
  console.log(`${cond ? "PASS" : "FAIL"} ${name}`);
  if (!cond) failures += 1;
};

const entries = (marks) => marks.map(([umaban, mark]) => ({ umaban: String(umaban), mark }));
// 案F: ◎-○3000 / ◎-▲2500 / ◎-★2000 / ○-▲1500 / ▲-★1000
const jraOdds = { source: "fixture-jra", finish: [1, 2, 3], values: { "wide:1-2": 2.0, "wide:1-3": 3.0, "wide:1-4": 5.0, "wide:2-3": 4.0, "wide:3-4": 6.0 } };
const localOdds = { source: "fixture-local", finish: [5, 6, 7], values: { "wide:5-6": 2.5, "wide:5-7": 3.5, "wide:5-8": 9.0, "wide:6-7": 4.5, "wide:7-8": 9.0 } };

const jraRace = { race_id: "TEST0001", race_date: "2026-12-05", entries: entries([[1, "◎"], [2, "○"], [3, "▲"], [4, "★"]]) };
const localRace = { race_id: "TEST0001", stream_id: "LOCAL", race_date: "2026-12-03", entries: entries([[5, "◎"], [6, "○"], [7, "▲"], [8, "★"]]), final_ticket_odds: localOdds };
const baseData = { timeline: { races: [] }, results: [jraRace], picks: [], hud: {}, bankroll: {} };
// JRA 遡及精算（race_id キー）が JRA レースにだけ付くこと。
const supplement = { races: [], retrospective_settlement: { TEST0001: jraOdds } };

// 1) JRA のみ: 払戻 = 3000*2.0 + 2500*3.0 + 1500*4.0 = 19500
const jraOnly = mergeMonitorData(baseData, supplement, [], null);
check("JRAのみ: 件数1", jraOnly.streams.JRA.n_races === 1);
check("JRAのみ: 投資10000", jraOnly.streams.JRA.total_stake === 10000);
check("JRAのみ: 払戻19500", jraOnly.streams.JRA.total_payout === 19500);
check("JRAのみ: hud連動", jraOnly.hud.total_profit === 9500);
check("JRAのみ: 隔離0", jraOnly.quarantine.count === 0);

// 2) 同じ race_id の地方レースを追加: 払戻 = 3000*2.5 + 2500*3.5 + 1500*4.5 = 23000
const mixed = mergeMonitorData(baseData, supplement, [], { races: [localRace] });
check("混在: 結果2件（混線なし）", mixed.results.length === 2);
check("混在: JRA集計は不変", mixed.streams.JRA.total_payout === 19500 && mixed.streams.JRA.n_races === 1);
check("混在: LOCAL集計は地方のみ", mixed.streams.LOCAL.total_payout === 23000 && mixed.streams.LOCAL.n_races === 1);
check("混在: 合計は金額と件数のみ", mixed.streams.combined.total_stake === 20000 && mixed.streams.combined.total_payout === 42500 && mixed.streams.combined.n_races === 2);
const mixedLocal = mixed.results.find((r) => r.stream_id === "LOCAL");
check("混在: 地方にJRA精算が流れない", mixedLocal.final_ticket_odds?.source === "fixture-local");
const mixedJra = mixed.results.find((r) => r.stream_id === "JRA");
check("混在: JRAに遡及精算が付く", mixedJra.final_ticket_odds?.source === "fixture-jra");

// 3) 未知ストリームと stream_id 欠落の地方入力は隔離され、JRA に混ざらない
const dirty = mergeMonitorData(baseData, supplement, [], { races: [
  { race_id: "TEST0002", stream_id: "BANEI", entries: entries([[1, "◎"], [2, "○"], [3, "▲"], [4, "★"]]), final_ticket_odds: localOdds },
  { race_id: "TEST0003", entries: entries([[1, "◎"], [2, "○"], [3, "▲"], [4, "★"]]), final_ticket_odds: localOdds },
] });
check("隔離: 2件が隔離される", dirty.quarantine.count === 2);
check("隔離: 結果はJRAの1件のみ", dirty.results.length === 1 && dirty.streams.JRA.n_races === 1);
check("隔離: LOCAL集計は0件", dirty.streams.LOCAL.n_races === 0);

console.log(failures === 0 ? "ALL PASS" : `${failures} FAILURES`);
process.exit(failures === 0 ? 0 : 1);
