// I1 回帰テスト: (stream_id, race_id) 結合境界の検証（合成データ、実データ0件）。
// 実行: node monitor/scripts/merge_data_selftest.mjs
import { mergeMonitorData } from "../src/lib/data.js";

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
const localRace = { race_id: "TEST0001", stream_id: "LOCAL", race_date: "2026-12-03", provisional: true, post_time: "2026-12-03T14:30:00+09:00", lock_verification: "verified", lock_receipt: { source: "github_push", commit: "a".repeat(40), recorded_at: "2026-12-03T05:00:00Z" }, final_status: "確定", official_result_id: "NAR-TEST-0001", entries: entries([[5, "◎"], [6, "○"], [7, "▲"], [8, "★"]]), final_ticket_odds: localOdds };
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

// 4) FRIDAY 独立検証の反例: 地方入力に JRA タグ＋同一 race_id を入れても中央を上書きできない
const hostile = mergeMonitorData(baseData, supplement, [], { races: [
  { race_id: "TEST0001", stream_id: "JRA", entries: entries([[9, "◎"], [10, "○"], [11, "▲"], [12, "★"]]), final_ticket_odds: localOdds },
] });
check("反例: JRAタグの地方入力は隔離される", hostile.quarantine.count === 1);
check("反例: 結果は中央の1件のまま", hostile.results.length === 1);
check("反例: 中央の精算は不変", hostile.results[0].final_ticket_odds?.source === "fixture-jra" && hostile.streams.JRA.total_payout === 19500);
check("反例: 中央の出走馬は不変", hostile.results[0].entries[0].umaban === "1");

// 5) JRA チャネル側の矛盾タグ（LOCAL 明示）も隔離する
const contra = mergeMonitorData(baseData, { races: [{ race_id: "TEST0009", stream_id: "LOCAL", entries: entries([[1, "◎"], [2, "○"], [3, "▲"], [4, "★"]]), final_ticket_odds: localOdds }], retrospective_settlement: {} }, [], null);
check("矛盾タグ: JRA入力のLOCAL行は隔離される", contra.quarantine.count === 1);
check("矛盾タグ: LOCAL集計に混ざらない", contra.streams.LOCAL.n_races === 0 && contra.results.length === 1);

// 6) 未確定の地方レースは結果欄に載らず、タイムラインにだけ出る。確定すると結果と地方集計に出る
const pending = mergeMonitorData(baseData, supplement, [], { races: [{ ...localRace, final_status: "未確定", final_ticket_odds: undefined }] });
check("未確定: 結果欄に載らない", pending.results.length === 1);
check("未確定: タイムラインには出る", pending.timeline.races.some((r) => r.stream_id === "LOCAL"));
check("未確定: LOCAL集計は0件", pending.streams.LOCAL.n_races === 0);
const settled = mergeMonitorData(baseData, supplement, [], { races: [localRace] });
check("確定後: 結果欄と地方集計に出る", settled.results.length === 2 && settled.streams.LOCAL.total_payout === 23000);

// 7) FRIDAY 再検証の反例: 未確定＋暫定オッズでは確定扱いにしない（公式確定状態が必須）
const provisional = mergeMonitorData(baseData, supplement, [], { races: [{ ...localRace, final_status: "未確定" }] });
check("未確定+暫定オッズ: 結果欄に載らない", provisional.results.length === 1);
check("未確定+暫定オッズ: LOCAL集計は0件・仮想払戻なし", provisional.streams.LOCAL.n_races === 0 && provisional.streams.LOCAL.total_payout === 0);
check("未確定+暫定オッズ: タイムラインには出る", provisional.timeline.races.some((r) => r.stream_id === "LOCAL"));

// 8) LOCAL 骨格（timeline 未着）でも TimelineStepper が落ちない契約:
//    結合出力の timeline レースは timeline を持たないことがあり、表示側は null 安全でなければならない。
import { readFileSync } from "node:fs";
const stepperSrc = readFileSync(new URL("../src/components/Stepper.jsx", import.meta.url), "utf8");
check("骨格契約: TimelineStepper は steps の null 安全化をしている", stepperSrc.includes("steps ?? []"));
check("骨格契約: 空状態の表示がある", stepperSrc.includes("処理履歴未着"));
const skeleton = mergeMonitorData(baseData, supplement, [], { races: [{ race_id: "TEST0030", stream_id: "LOCAL", race_date: "2026-12-03", race_name: "骨格", entries: [] }] });
check("骨格契約: timeline 未着のままタイムラインに出る", skeleton.timeline.races.some((r) => r.race_id === "TEST0030" && r.timeline === undefined));

// 9) I2: 地方台帳の版管理（訂正は版の追加、有効版だけが集計に入る、同版重複は冪等）
const v1 = { ...localRace, result_version: 1, official_result_id: "NAR-TEST-1" };
const v2 = { ...localRace, result_version: 2, official_result_id: "NAR-TEST-1", final_ticket_odds: { source: "https://example.com/rev", finish: [5, 6, 9], values: { "wide:5-6": 3.0 } } };
const versioned = mergeMonitorData(baseData, supplement, [], { races: [v1, v2] });
check("版管理: 有効版(v2)だけが地方集計に入る", versioned.streams.LOCAL.total_payout === 3000 * 3.0 && versioned.results.length === 2);
check("版管理: 台帳に両版が残り v1 は superseded", versioned.streams.LOCAL.ledger.length === 2 && versioned.streams.LOCAL.ledger.find((e) => e.result_version === 1)?.status === "superseded" && versioned.streams.LOCAL.ledger.find((e) => e.result_version === 2)?.status === "settled");
const dup = mergeMonitorData(baseData, supplement, [], { races: [v1, v1] });
check("版管理: 同版の重複投入は二重計上しない", dup.streams.LOCAL.n_races === 1 && dup.streams.LOCAL.total_payout === 23000);
const pendLed = mergeMonitorData(baseData, supplement, [], { races: [{ race_id: "TEST0040", stream_id: "LOCAL", race_date: "2026-12-09", race_name: "未確定", entries: [] }] });
check("版管理: 未確定は台帳に pending で残る", pendLed.streams.LOCAL.ledger[0]?.status === "pending" && pendLed.streams.LOCAL.ledger[0]?.stake === null);

// 10) 確定ゲート: 同版の内容不一致は順序に依らず全て隔離し、確定タグだけの行は settled にしない
const conflictA = { ...localRace, race_id: "TEST0050", result_version: 1 };
const conflictB = { ...localRace, race_id: "TEST0050", result_version: 1, final_ticket_odds: { source: "https://example.com/x", finish: [5, 6, 9], values: { "wide:5-6": 7.5 } } };
const c1 = mergeMonitorData(baseData, supplement, [], { races: [conflictA, conflictB] });
const c2 = mergeMonitorData(baseData, supplement, [], { races: [conflictB, conflictA] });
check("同版不一致: どちらの順でも地方集計は0", c1.streams.LOCAL.total_payout === 0 && c2.streams.LOCAL.total_payout === 0 && c1.streams.LOCAL.n_races === 0);
check("同版不一致: 両行とも隔離され台帳は quarantined", c1.quarantine.items.some((q) => q.race_id === "TEST0050") && c1.streams.LOCAL.ledger.filter((e) => e.race_id === "TEST0050").every((e) => e.status === "quarantined"));
const tagOnly = mergeMonitorData(baseData, supplement, [], { races: [{ race_id: "TEST0051", stream_id: "LOCAL", race_date: "2026-12-03", final_status: "確定", entries: [] }] });
check("確定タグのみ: 集計に入らず台帳は unverifiable", tagOnly.streams.LOCAL.n_races === 0 && tagOnly.streams.LOCAL.ledger[0]?.status === "unverifiable" && tagOnly.results.length === 1);
const noLock = mergeMonitorData(baseData, supplement, [], { races: [{ ...localRace, race_id: "TEST0052", entries: entries([[5, ""], [6, ""], [7, ""], [8, ""]]), ticket_plan: undefined }] });
check("ロック証跡なし: settled にしない", noLock.streams.LOCAL.ledger[0]?.status === "unverifiable" && noLock.streams.LOCAL.n_races === 0);

check("ヘッダー: 合計はcombined", mixed.hud.total_profit === 22500);
check("ヘッダー: 中央／地方の内訳", mixed.hud.jra_profit === 9500 && mixed.hud.local_profit === 13000);
check("ヘッダー: 回収率は内訳のみ", mixed.hud.roi_pct === null && mixed.hud.jra_roi_pct === 195 && mixed.hud.local_roi_pct === 230);
check("公式確定の地方に暫定バッジは付かない", mixed.timeline.races.find((r) => r.stream_id === "LOCAL")?.provisional === false);
check("未確定の暫定表示は残る", provisional.timeline.races.find((r) => r.stream_id === "LOCAL")?.provisional === true);
for (const [label, overrides] of [
  ["ロック証明なし", { lock_receipt: undefined, locked_at: "2026-12-03T14:00:00+09:00" }],
  ["時刻未検証", { lock_verification: "unverified_timing" }],
  ["発走時刻以降の証明", { lock_receipt: { ...localRace.lock_receipt, recorded_at: "2026-12-03T05:30:00Z" } }],
]) {
  const held = mergeMonitorData(baseData, supplement, [], { races: [{ ...localRace, ...overrides }] });
  check(label + ": 未確認・金額なし", held.streams.LOCAL.ledger[0]?.status === "unverifiable"
    && held.streams.LOCAL.ledger[0]?.payout === null && held.hud.total_profit === 9500);
  check(label + ": 公式結果確定と精算確認は別", held.timeline.races.find((r) => r.stream_id === "LOCAL")?.provisional === false);
}

// 11) API 作成のロック証跡は監査済みのレース・コミット・時刻・買い目が一致するときだけ受理する。
const published = JSON.parse(readFileSync(new URL("../public/local_races.json", import.meta.url), "utf8"));
const apiRows = published.races.filter((r) => r.race_date === "2026-12-03" && r.lock_receipt?.source === "github_api_commit");
const apiMerged = mergeMonitorData(baseData, supplement, [], { races: apiRows });
check("監査済みAPI証跡: 12/3の7件を精算できる", apiRows.length === 7
  && apiRows.every((r) => r.race_date === "2026-12-03")
  && apiMerged.streams.LOCAL.ledger.length === 7 && apiMerged.streams.LOCAL.ledger.every((r) => r.status === "settled"));
const reviewed = apiRows[0];
for (const [label, patch] of [
  ["別レース", { race_id: "TEST-OTHER" }],
  ["別コミット", { lock_receipt: { ...reviewed.lock_receipt, commit: "a".repeat(40) } }],
  ["別時刻", { lock_receipt: { ...reviewed.lock_receipt, recorded_at: "2026-12-03T00:00:00Z" } }],
  ["買い目の改変", { ticket_plan: { ...reviewed.ticket_plan, tickets: [] } }],
  ["発走後", { actual_post_time: reviewed.lock_receipt.recorded_at }],
  ["公式結果IDなし", { official_result_id: null }],
]) {
  const rejected = mergeMonitorData(baseData, supplement, [], { races: [{ ...reviewed, ...patch }] });
  check("監査済みAPI証跡/" + label + ": 精算しない", rejected.streams.LOCAL.ledger[0]?.status === "unverifiable");
}


const fridayOiIds = ["20261204-ohi-7r","20261204-ohi-8r","20261204-ohi-9r","20261204-ohi-12r"];
const fridayOiReceipts = published.races.filter((r) => r.race_date === "2026-12-04" && r.basho === "大井" && r.lock_receipt?.source === "github_api_commit");
check("12/4大井: 窓内4件だけが証跡付与", JSON.stringify(fridayOiReceipts.map((r) => r.race_id).sort()) === JSON.stringify([...fridayOiIds].sort()));
const fridayOi = mergeMonitorData(baseData, supplement, [], { races: fridayOiReceipts }).streams.LOCAL.ledger;
const fridayOiExpected = [{"id":"20261204-ohi-7r","n":7,"stake":10000,"payout":5800,"net":-4200},{"id":"20261204-ohi-8r","n":8,"stake":10000,"payout":6500,"net":-3500},{"id":"20261204-ohi-9r","n":9,"stake":10000,"payout":10400,"net":400},{"id":"20261204-ohi-12r","n":12,"stake":10000,"payout":4500,"net":-5500}];
check("12/4大井: 公式確定かつ窓内証跡付きのみ精算", fridayOi.filter((r) => r.status === "settled").length === fridayOiExpected.length);
for (const want of fridayOiExpected) {
  const actual = fridayOi.find((r) => r.race_id === want.id);
  check("12/4大井: " + want.n + "Rの凍結プランどおりの仮想精算", !!actual && actual.status === "settled" && actual.stake === want.stake && actual.payout === want.payout && actual.net_profit === want.net);
}
for (const race of fridayOiReceipts) {
  const changed = { ...race, lock_receipt: { ...race.lock_receipt, recorded_at: "2026-12-04T00:00:00Z" } };
  check("12/4大井: " + race.race_id + "の証跡改変を拒否", mergeMonitorData(baseData, supplement, [], { races: [changed] }).streams.LOCAL.ledger[0]?.status !== "settled");
}

console.log(failures === 0 ? "ALL PASS" : `${failures} FAILURES`);
process.exit(failures === 0 ? 0 : 1);
