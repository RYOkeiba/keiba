// ダッシュボードのデータ層（新規実装）。
// 入力: dashboard_data.json（JRA正本）/ historical_supplement.json / local_races.json（地方）/ provisional-*.json（ロック済み予想）
// 契約:
// - 結合キーは (stream_id, race_id)。入力チャネルごとに出所ストリームを固定し、矛盾するタグは隔離する。
// - 地方の settled は「公式の確定状態＋公式結果ID＋計算可能な払戻＋発走前ロックの証跡」が全て揃った場合だけ。
// - 地方の訂正は result_version の追加で表す。同版の内容不一致は全て隔離する（順序依存を作らない）。
// - 集計はストリーム別に返し、表示側では再計算しない。
import { ladderTotals, ladderBreakdown } from "./ticketFormat.js";
import { reviewedApiLocks } from "./reviewedApiLocks.js";

export const KNOWN_STREAMS = ["JRA", "LOCAL"];
export const streamKey = (streamId, raceId) => `${streamId}:${raceId}`;

const FINISHED = ["確定", "finished", "settled"];
export const isFinishedLocal = (race) => FINISHED.includes(race.final_status);

function normalizeRaces(rows, channel, quarantine) {
  const out = [];
  for (const race of rows ?? []) {
    if (!race?.race_id) {
      quarantine.push({ race_id: null, stream_id: race?.stream_id ?? null, reason: "race_idなし" });
      continue;
    }
    if (channel === "LOCAL") {
      if (race.stream_id !== "LOCAL") {
        quarantine.push({ race_id: race.race_id, stream_id: race.stream_id ?? null, reason: "地方入力は明示LOCALのみ受理" });
        continue;
      }
      out.push({ ...race, stream_id: "LOCAL" });
      continue;
    }
    if (race.stream_id != null && race.stream_id !== "JRA") {
      quarantine.push({ race_id: race.race_id, stream_id: race.stream_id, reason: "出所（JRA）と矛盾するstream_id" });
      continue;
    }
    out.push({ ...race, stream_id: "JRA" });
  }
  return out;
}

const versionOf = (race) => (Number.isFinite(race.result_version) ? race.result_version : 1);

const canonical = (v) => {
  if (Array.isArray(v)) return `[${v.map(canonical).join(",")}]`;
  if (v && typeof v === "object") return `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}:${canonical(v[k])}`).join(",")}}`;
  return JSON.stringify(v) ?? "null";
};

const MARKS = ["◎", "○", "▲", "★"];
const hasLockPlan = (race) =>
  Boolean(race.ticket_plan) || MARKS.every((m) => (race.entries ?? []).some((e) => e.mark === m));

const zonedTime = (value) => typeof value === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? Date.parse(value) : NaN;
const hasVerifiedLock = (race, actionWitnesses) => {
  const receipt = race.lock_receipt;
  const scheduled = typeof race.post_time === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?$/.test(race.post_time)
    ? race.post_time + "+09:00" : race.post_time;
  const start = zonedTime(race.actual_post_time ?? scheduled);
  const observed = zonedTime(receipt?.recorded_at);
  if (race.lock_verification !== "verified" || !/^[0-9a-f]{40}$/.test(receipt?.commit ?? "")
    || !Number.isFinite(observed) || !(observed < start)) return false;
  if (receipt.source === "github_push") return true;
  if (race.stream_id !== "LOCAL" || receipt.source !== "github_api_commit") return false;
  const witnessed = actionWitnesses?.version === 1 && Object.hasOwn(actionWitnesses.races ?? {}, race.race_id)
    ? actionWitnesses.races[race.race_id] : null;
  const attribution = receipt.server_attribution;
  const native = attribution?.author === "github-actions[bot]" && attribution?.committer === "web-flow"
    && attribution?.verification === "valid" && attribution?.path === "monitor/public/local_races.json"
    && /^[0-9a-f]{40}$/.test(attribution?.blob ?? "");
  const proposedPost = zonedTime(race.post_time);
  const leadMinutes = (proposedPost - observed) / 60000;
  if (witnessed && native && /^[0-9a-f]{40}$/.test(receipt.parent ?? "") && receipt.parent !== receipt.commit
    && /^[0-9a-f]{64}$/.test(receipt.plan_sha256 ?? "") && /^[1-9]\d*$/.test(receipt.run_id ?? "")
    && /^[1-9]\d*$/.test(receipt.run_attempt ?? "") && leadMinutes >= 15 && leadMinutes <= 75
    && witnessed.post_time === race.post_time && canonical(witnessed.lock_receipt) === canonical(receipt)
    && canonical(witnessed.ticket_plan) === canonical(race.ticket_plan)
    && race.ticket_plan?.actions?.run_id === receipt.run_id && race.ticket_plan?.actions?.run_attempt === receipt.run_attempt
    && zonedTime(receipt.run_started_at) <= observed && zonedTime(race.ticket_plan.locked_at) <= observed) return true;
  const reviewed = reviewedApiLocks.get(race.race_id);
  return !!reviewed && reviewed.commit === receipt.commit && reviewed.recorded_at === receipt.recorded_at
    && canonical(reviewed.ticket_plan) === canonical(race.ticket_plan);
};

export function settledGateMissing(race, actionWitnesses) {
  const missing = [];
  if (!isFinishedLocal(race)) missing.push("公式の確定状態なし");
  if (!race.official_result_id) missing.push("公式結果IDなし");
  const odds = race.final_ticket_odds;
  if (!odds || !Array.isArray(odds.finish) || odds.finish.length < 3 || !odds.values || Object.keys(odds.values).length === 0) {
    missing.push("計算可能な払戻なし");
  }
  if (!hasLockPlan(race) || !hasVerifiedLock(race, actionWitnesses)) missing.push("発走前ロックの証跡なし");
  return missing;
}

// 地方入力を「有効版の決定」「各行の状態」「台帳」に分解する。
function resolveLocal(localInput, quarantine, actionWitnesses) {
  const byRace = new Map();
  for (const race of localInput) {
    if (!byRace.has(race.race_id)) byRace.set(race.race_id, []);
    byRace.get(race.race_id).push(race);
  }
  const effectiveByRace = new Map();
  const rowStatus = new Map();
  for (const [raceId, rows] of byRace) {
    const byVersion = new Map();
    for (const race of rows) {
      const v = versionOf(race);
      if (!byVersion.has(v)) byVersion.set(v, new Map());
      byVersion.get(v).set(canonical(race), race);
    }
    const versionsDesc = [...byVersion.keys()].sort((a, b) => b - a);
    for (const v of versionsDesc) {
      if (byVersion.get(v).size > 1) {
        for (const race of rows.filter((r) => versionOf(r) === v)) {
          rowStatus.set(race, "quarantined");
          quarantine.push({ race_id: raceId, stream_id: "LOCAL", reason: `同版(version=${v})で内容が不一致` });
        }
      }
    }
    for (const v of versionsDesc) {
      const distinct = byVersion.get(v);
      if (distinct.size === 1) {
        effectiveByRace.set(raceId, [...distinct.values()][0]);
        break;
      }
    }
    for (const race of rows) {
      if (rowStatus.has(race)) continue;
      if (effectiveByRace.get(raceId) === race) {
        rowStatus.set(race, settledGateMissing(race, actionWitnesses).length === 0 ? "settled" : isFinishedLocal(race) ? "unverifiable" : "pending");
      } else {
        rowStatus.set(race, "superseded");
      }
    }
  }
  const ledger = localInput.map((race) => {
    const status = rowStatus.get(race) ?? "pending";
    const one = status === "settled" ? ladderTotals([race]) : null;
    return {
      race_id: race.race_id,
      race_name: race.race_name ?? null,
      official_result_id: race.official_result_id ?? null,
      result_version: versionOf(race),
      status,
      reasons: status === "unverifiable" ? settledGateMissing(race, actionWitnesses) : undefined,
      stake: one ? one.total_stake : null,
      payout: one ? one.total_payout : null,
      net_profit: one ? one.net_profit : null,
    };
  });
  return { effective: [...effectiveByRace.values()], rowStatus, ledger };
}

export function mergeMonitorData(data, supplement, forecasts, local, actionWitnesses) {
  const quarantine = [];
  const timelineIn = normalizeRaces(data.timeline?.races ?? [], "JRA", quarantine);
  const baseResults = normalizeRaces(data.results ?? [], "JRA", quarantine);
  const history = normalizeRaces(supplement?.races ?? [], "JRA", quarantine);
  const picksIn = normalizeRaces(data.picks ?? [], "JRA", quarantine);
  const localInput = normalizeRaces(local?.races ?? [], "LOCAL", quarantine);
  const lockedList = normalizeRaces((forecasts ?? []).flatMap((file) => file?.races ?? []), "JRA", quarantine);

  const { effective: localRaces, rowStatus, ledger } = resolveLocal(localInput, quarantine, actionWitnesses);
  const localFinished = localRaces.filter((race) => rowStatus.get(race) === "settled");

  const lockedHistory = history.filter((race) => race.final_status === 'settled' && race.postrace_evaluation?.locked_blob);
  const resultsPool = [...lockedHistory, ...baseResults, ...localFinished];
  const recordedResults = new Map(resultsPool.map((race) => [streamKey(race.stream_id, race.race_id), race]));
  const settlements = new Map(
    Object.entries(supplement?.retrospective_settlement ?? {}).map(([raceId, value]) => [streamKey("JRA", raceId), value]),
  );
  const locked = new Map(lockedList.map((race) => [streamKey(race.stream_id, race.race_id), race]));

  const finishedKeys = new Set(resultsPool.map((race) => streamKey(race.stream_id, race.race_id)));
  const officialLocalKeys = new Set(localRaces.filter((race) => isFinishedLocal(race) && race.official_result_id)
    .map((race) => streamKey(race.stream_id, race.race_id)));
  const merge = (rows, extra) => {
    const byKey = new Map(rows.map((race) => [streamKey(race.stream_id, race.race_id), race]));
    for (const race of extra) {
      const k = streamKey(race.stream_id, race.race_id);
      if (!byKey.has(k)) byKey.set(k, race);
    }
    return Array.from(byKey.values(), (race) => {
      const k = streamKey(race.stream_id, race.race_id);
      const forecast = locked.get(k);
      const result = recordedResults.get(k);
      return {
        ...race,
        ...(result && { entries: result.entries, bets_and_results: result.bets_and_results }),
        ...(forecast && { entries: forecast.entries, provisional: true, ticket_plan: forecast.ticket_plan }),
        ...((finishedKeys.has(k) || officialLocalKeys.has(k)) && { provisional: false }),
        final_ticket_odds: settlements.get(k) ?? result?.final_ticket_odds ?? race.final_ticket_odds,
      };
    });
  };

  const upcoming = Array.from(locked.values()).filter((race) => !finishedKeys.has(streamKey(race.stream_id, race.race_id)));
  const mergedResults = merge(resultsPool, history);
  const jraResults = mergedResults.filter((race) => race.stream_id === "JRA");
  const localResults = mergedResults.filter((race) => race.stream_id === "LOCAL");

  const t = ladderTotals(jraResults);
  const bd = ladderBreakdown(jraResults);
  const lt = ladderTotals(localResults);
  const streams = {
    JRA: t,
    LOCAL: { ...lt, ledger },
    combined: {
      n_races: t.n_races + lt.n_races,
      n_skipped: t.n_skipped + lt.n_skipped,
      n_unsettled: t.n_unsettled + lt.n_unsettled,
      total_stake: t.total_stake + lt.total_stake,
      total_payout: t.total_payout + lt.total_payout,
      net_profit: t.net_profit + lt.net_profit,
    },
  };
  const hud = data.hud ?? {};
  const bank = data.bankroll ?? {};
  return {
    ...data,
    timeline: { ...data.timeline, races: merge(timelineIn, [...history, ...upcoming, ...localRaces]) },
    picks: merge(picksIn, upcoming),
    results: mergedResults,
    streams,
    quarantine: { count: quarantine.length, items: quarantine },
    hud: {
      ...hud,
      total_profit: streams.combined.net_profit,
      jra_profit: t.net_profit,
      local_profit: lt.net_profit,
      jra_roi_pct: t.roi_pct,
      local_roi_pct: lt.roi_pct,
      roi_pct: null,
      legacy_total_profit: hud.total_profit ?? null,
      legacy_roi_pct: hud.roi_pct ?? null,
      ladder_n_races: t.n_races,
    },
    bankroll: {
      ...bank,
      total_stake: t.total_stake,
      total_payout: t.total_payout,
      net_profit: t.net_profit,
      roi_pct: t.roi_pct,
      hit_rate_pct: t.hit_rate_pct,
      n_races: t.n_races,
      n_skipped: t.n_skipped,
      chart_series: bd.chart_series,
      by_month: bd.by_month,
      by_bet_type: bd.by_bet_type,
      max_drawdown: bd.max_drawdown,
      legacy: {
        total_stake: bank.total_stake ?? null,
        total_payout: bank.total_payout ?? null,
        net_profit: bank.net_profit ?? null,
        roi_pct: bank.roi_pct ?? null,
        n_races: bank.n_races ?? null,
        by_month: bank.by_month ?? null,
        by_bet_type: bank.by_bet_type ?? null,
        chart_series: bank.chart_series ?? null,
      },
    },
  };
}

