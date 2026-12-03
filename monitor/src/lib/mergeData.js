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
  // I2: 地方台帳の版管理。同一 race_id の複数レコードは result_version 最大のものだけを有効とし、
  // 旧版は集計に入れず台帳に superseded として残す（訂正は上書きではなく版の追加で表す）。
  // result_version が無いレコードは版1として扱う。同版の重複は1件に畳む（冪等）。
  const versionOf = (race) => (Number.isFinite(race.result_version) ? race.result_version : 1);
  const effectiveByRace = new Map();
  for (const race of localInput) {
    const cur = effectiveByRace.get(race.race_id);
    if (!cur || versionOf(race) > versionOf(cur)) effectiveByRace.set(race.race_id, race);
  }
  const localRaces = [...effectiveByRace.values()];
  const localLedger = localInput.map((race) => {
    const effective = effectiveByRace.get(race.race_id) === race;
    const settled = effective && isFinishedLocal(race);
    const one = settled ? ladderTotals([race]) : null;
    return {
      race_id: race.race_id,
      race_name: race.race_name ?? null,
      official_result_id: race.official_result_id ?? null,
      result_version: versionOf(race),
      status: !effective ? "superseded" : settled ? "settled" : "pending",
      stake: one ? one.total_stake : null,
      payout: one ? one.total_payout : null,
      net_profit: one ? one.net_profit : null,
    };
  });
  const lockedList = normalizeRaces((forecasts ?? []).flatMap((file) => file?.races ?? []), "JRA", quarantine);

  // 未確定の地方レースは結果欄に載せない（タイムラインのみ）。確定分だけ結果プールへ入れる。
  const localFinished = localRaces.filter(isFinishedLocal);
  const localPending = localRaces.filter((race) => !isFinishedLocal(race));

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
