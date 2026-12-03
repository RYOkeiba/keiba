import { ladderTotals, ladderBreakdown } from "./ticketFormat.js";

// ストリーム境界（Issue #202 / I1）。結合は全て (stream_id, race_id) の複合キーで行う。
// 入力チャネルごとに出所のストリームを固定する:
// - JRA チャネル（dashboard_data / historical_supplement / provisional）: stream_id が無い行は
//   出所が JRA と確定しているため JRA を補う。JRA 以外の明示タグは出所と矛盾するため隔離する。
// - LOCAL チャネル（local_races.json）: 明示された LOCAL のみ受理する。欠落・JRA・未知は全て隔離する
//   （地方入力経由で中央の結果や精算を上書きできないようにするため）。
// 隔離した行は件数と理由を data.quarantine に残し、どの集計にも混ぜない。
export const KNOWN_STREAMS = ["JRA", "LOCAL"];
export const streamKey = (streamId, raceId) => `${streamId}:${raceId}`;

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
    // JRA チャネル
    if (race.stream_id != null && race.stream_id !== "JRA") {
      quarantine.push({ race_id: race.race_id, stream_id: race.stream_id, reason: "出所（JRA）と矛盾するstream_id" });
      continue;
    }
    out.push({ ...race, stream_id: "JRA" });
  }
  return out;
}

// 地方の確定判定は公式の確定状態を必須とする（暫定オッズの存在だけでは確定にしない）。
const isFinishedLocal = (race) => ["確定", "finished", "settled"].includes(race.final_status);

export function mergeMonitorData(data, supplement, forecasts, local) {
  const quarantine = [];
  const timelineIn = normalizeRaces(data.timeline?.races ?? [], "JRA", quarantine);
  const baseResults = normalizeRaces(data.results ?? [], "JRA", quarantine);
  const history = normalizeRaces(supplement?.races ?? [], "JRA", quarantine);
  const picksIn = normalizeRaces(data.picks ?? [], "JRA", quarantine);
  const localInput = normalizeRaces(local?.races ?? [], "LOCAL", quarantine);
  // I2: 地方台帳の版管理と確定ゲート。
  // - 同一 race_id は result_version 最大の有効版だけを集計対象にする。旧版は superseded として台帳に残す。
  // - 同版で内容が異なる行は順序依存を避けるため全て隔離する（同一内容の重複だけを1件に畳む）。
  // - settled は「公式の確定状態＋公式結果ID＋計算可能な払戻＋発走前ロックの証跡」が全て揃った場合だけ。
  //   確定タグだけの行は unverifiable として集計に入れない。
  const versionOf = (race) => (Number.isFinite(race.result_version) ? race.result_version : 1);
  const canonical = (v) => {
    if (Array.isArray(v)) return `[${v.map(canonical).join(",")}]`;
    if (v && typeof v === "object") return `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}:${canonical(v[k])}`).join(",")}}`;
    return JSON.stringify(v) ?? "null";
  };
  const hasLockEvidence = (race) =>
    Boolean(race.ticket_plan) || ["◎", "○", "▲", "★"].every((m) => (race.entries ?? []).some((e) => e.mark === m));
  const settledGate = (race) => {
    const missing = [];
    if (!isFinishedLocal(race)) missing.push("公式の確定状態なし");
    if (!race.official_result_id) missing.push("公式結果IDなし");
    const odds = race.final_ticket_odds;
    if (!odds || !Array.isArray(odds.finish) || odds.finish.length < 3 || !odds.values || Object.keys(odds.values).length === 0) missing.push("計算可能な払戻なし");
    if (!hasLockEvidence(race)) missing.push("発走前ロックの証跡なし");
    return missing;
  };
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
    const versions = [...byVersion.keys()].sort((a, b) => b - a);
    for (const v of versions) {
      const distinct = byVersion.get(v);
      if (distinct.size > 1) {
        for (const race of rows.filter((r) => versionOf(r) === v)) {
          rowStatus.set(race, "quarantined");
          quarantine.push({ race_id: raceId, stream_id: "LOCAL", reason: `同版(version=${v})で内容が不一致` });
        }
      }
    }
    for (const v of versions) {
      const distinct = byVersion.get(v);
      if (distinct.size === 1) {
        effectiveByRace.set(raceId, [...distinct.values()][0]);
        break;
      }
    }
    for (const race of rows) {
      if (rowStatus.has(race)) continue;
      if (effectiveByRace.get(raceId) === race) {
        rowStatus.set(race, settledGate(race).length === 0 ? "settled" : isFinishedLocal(race) ? "unverifiable" : "pending");
      } else {
        rowStatus.set(race, "superseded");
      }
    }
  }
  const localRaces = [...effectiveByRace.values()];
  const localLedger = localInput.map((race) => {
    const status = rowStatus.get(race) ?? "pending";
    const one = status === "settled" ? ladderTotals([race]) : null;
    return {
      race_id: race.race_id,
      race_name: race.race_name ?? null,
      official_result_id: race.official_result_id ?? null,
      result_version: versionOf(race),
      status,
      reasons: status === "unverifiable" ? settledGate(race) : undefined,
      stake: one ? one.total_stake : null,
      payout: one ? one.total_payout : null,
      net_profit: one ? one.net_profit : null,
    };
  });
  const lockedList = normalizeRaces((forecasts ?? []).flatMap((file) => file?.races ?? []), "JRA", quarantine);

  // 結果プールへ入れるのは確定ゲートを通った地方レースだけ（未確定・要確認はタイムラインのみ）。
  const localFinished = localRaces.filter((race) => rowStatus.get(race) === "settled");
  const localPending = localRaces.filter((race) => rowStatus.get(race) !== "settled");

  const resultsPool = [...baseResults, ...localFinished];
  const recordedResults = new Map(resultsPool.map((race) => [streamKey(race.stream_id, race.race_id), race]));
  // 遡及精算は JRA の正本のみ。複合キー化により地方レースへは構造的に流れない。
  const settlements = new Map(
    Object.entries(supplement?.retrospective_settlement ?? {}).map(([raceId, value]) => [streamKey("JRA", raceId), value]),
  );
  const locked = new Map(lockedList.map((race) => [streamKey(race.stream_id, race.race_id), race]));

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
        final_ticket_odds: settlements.get(k) ?? result?.final_ticket_odds ?? race.final_ticket_odds,
      };
    });
  };

  const finishedKeys = new Set(resultsPool.map((race) => streamKey(race.stream_id, race.race_id)));
  const upcoming = Array.from(locked.values()).filter((race) => !finishedKeys.has(streamKey(race.stream_id, race.race_id)));
  const mergedResults = merge(resultsPool, history);
  const jraResults = mergedResults.filter((race) => race.stream_id === "JRA");
  const localResults = mergedResults.filter((race) => race.stream_id === "LOCAL");
  // ヘッダー・収支の累計は従来どおり JRA の案F集計で統一する（地方は streams 側に分離して返す）。
  const t = ladderTotals(jraResults);
  const bd = ladderBreakdown(jraResults);
  const lt = ladderTotals(localResults);
  const streams = {
    JRA: t,
    LOCAL: { ...lt, ledger: localLedger },
    // 合計は金額と件数だけを加算する（ROI・回収率・勝率などは統合しない）。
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
    hud: { ...hud, total_profit: t.net_profit, roi_pct: t.roi_pct, legacy_total_profit: hud.total_profit ?? null, legacy_roi_pct: hud.roi_pct ?? null, ladder_n_races: t.n_races },
    bankroll: { ...bank, total_stake: t.total_stake, total_payout: t.total_payout, net_profit: t.net_profit, roi_pct: t.roi_pct, hit_rate_pct: t.hit_rate_pct, n_races: t.n_races, n_skipped: t.n_skipped,
      chart_series: bd.chart_series, by_month: bd.by_month, by_bet_type: bd.by_bet_type, max_drawdown: bd.max_drawdown,
      legacy: { total_stake: bank.total_stake ?? null, total_payout: bank.total_payout ?? null, net_profit: bank.net_profit ?? null, roi_pct: bank.roi_pct ?? null, n_races: bank.n_races ?? null,
        by_month: bank.by_month ?? null, by_bet_type: bank.by_bet_type ?? null, chart_series: bank.chart_series ?? null } },
  };
}
