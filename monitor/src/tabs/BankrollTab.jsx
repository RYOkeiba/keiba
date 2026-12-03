import { settleHistory } from "../lib/ticketFormat";
import { useState } from "react";
import { formatYen, formatPct } from "../lib/format";
import CumulativeChart from "../components/CumulativeChart";
import PayoutHistory from "../components/PayoutHistory";

function Kpi({ label, value, positive }) {
  return (
    <div className="rounded-lg border border-white/10 bg-surface-light p-2.5">
      <div className="text-[10px] text-slate-500">{label}</div>
      <div
        className={`num mt-0.5 text-[15px] font-extrabold ${
          positive === undefined ? "text-slate-100" : positive ? "text-emerald" : "text-coral"
        }`}
      >
        {value}
      </div>
    </div>
  );
}


function HistoricalSettlement({ races }) {
  const rows = [...races].sort((a, b) => b.race_date.localeCompare(a.race_date))
    .map((race) => ({ race, ...settleHistory(race) }));
  const settled = rows.filter((row) => !row.reason);
  const stake = settled.reduce((sum, row) => sum + row.stake, 0);
  const payout = settled.reduce((sum, row) => sum + row.payout, 0);
  return (
    <section className="rounded-xl border border-white/10 bg-surface p-3">
      <h2 className="text-[13px] font-bold text-gold">新フォーマット遡及精算（仮想戦績）</h2>
      <p className="mt-1 text-[11px] text-slate-400">精算済み {settled.length} / {rows.length} レース</p>
      {settled.length > 0 && (
        <p className="mt-1 text-[12px] text-slate-200">投資 {formatYen(stake)} / 払戻 {formatYen(payout)} / 純損益 {formatYen(payout - stake)} / 回収率（ROI） {formatPct(stake > 0 ? (payout / stake) * 100 : null)}</p>
      )}
      <ul className="mt-2 space-y-1 text-[12px] text-slate-200">
        {rows.map(({ race, reason, missingOdds, profit }) => (
          <li key={(race.stream_id ?? 'JRA') + ':' + race.race_id}>
            {race.race_date} {race.race_name} — {reason || formatYen(profit)}
            {missingOdds && ' / 精算不可（オッズなし）'}
            {race.final_ticket_odds?.source && (
              <a className="ml-2 underline" href={race.final_ticket_odds.source} target="_blank" rel="noreferrer">{race.stream_id === "LOCAL" ? "確定払戻（地方）" : "JRA確定払戻"}</a>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function BankrollTab({ bankroll, races = [] }) {
  const [segment, setSegment] = useState("historical");
  if (!bankroll) return null;

  return (
    <div className="space-y-4 px-4 py-4">
      <div className="grid grid-cols-2 gap-1 rounded-lg border border-white/10 bg-surface p-1">
        {[
          { key: "historical", label: "遡及精算" },
          { key: "live", label: "旧方式の戦績" },
          { key: "backtest", label: "バックテスト検証値" },
          { key: "payout-history", label: "長期シミュレーション" },
        ].map((s) => (
          <button
            key={s.key}
            type="button"
            onClick={() => setSegment(s.key)}
            className={`flex-1 rounded-md py-1.5 text-[12px] font-bold ${
              segment === s.key ? "bg-emerald/15 text-emerald" : "text-slate-500"
            }`}
            style={{ minHeight: 40 }}
          >
            {s.label}
          </button>
        ))}
      </div>

      {segment === "payout-history" ? <PayoutHistory /> : segment === "historical" ? <HistoricalSettlement races={races} /> : segment === "live" ? (
        <>
          <p className="text-[11px] text-slate-500">{bankroll.status}(data/stats/bets_ledger.jsonl 実データ集計)</p>
          <div className="grid grid-cols-2 gap-2">
            <Kpi label="累計投資" value={formatYen(bankroll.total_stake)} />
            <Kpi label="累計払戻" value={formatYen(bankroll.total_payout)} />
            <Kpi label="純損益" value={formatYen(bankroll.net_profit)} positive={bankroll.net_profit >= 0} />
            <Kpi label="ROI" value={formatPct(bankroll.roi_pct)} positive={(bankroll.roi_pct ?? 0) >= 100} />
            <Kpi label="的中率" value={formatPct(bankroll.hit_rate_pct)} />
            <Kpi label="最大ドローダウン" value={formatYen(bankroll.max_drawdown)} positive={false} />
          </div>

          <section className="rounded-xl border border-white/10 bg-surface p-3">
            <h2 className="mb-2 text-[13px] font-bold text-slate-300">累計収支推移</h2>
            <CumulativeChart series={bankroll.chart_series} />
          </section>

          {bankroll.baseline_diff && (
            <section className="rounded-xl border border-white/10 bg-surface p-3">
              <h2 className="mb-1 text-[13px] font-bold text-slate-300">1番人気単勝との比較</h2>
              <p className="num text-[12px] text-slate-300">
                差(AI−1番人気): {formatPct(bankroll.baseline_diff.mean_diff_pct)} / 95%CI [
                {formatPct(bankroll.baseline_diff.ci_low_pct)}, {formatPct(bankroll.baseline_diff.ci_high_pct)}]
                (n={bankroll.baseline_diff.n_paired})
              </p>
              <p className="mt-1 text-[11px] text-slate-500">判定: {bankroll.baseline_diff.tier}</p>
            </section>
          )}

          <section className="rounded-xl border border-white/10 bg-surface p-3">
            <h2 className="mb-2 text-[13px] font-bold text-slate-300">券種別成績</h2>
            <div className="space-y-1.5">
              {bankroll.by_bet_type.map((bt) => (
                <div key={bt.bet_type} className="flex items-center justify-between text-[12px]">
                  <span className="truncate text-slate-300">{bt.bet_type}</span>
                  <span className="num text-slate-500">n={bt.n}</span>
                  <span className="num font-bold text-slate-100">{formatPct(bt.roi_pct)}</span>
                </div>
              ))}
            </div>
          </section>

          <section className="rounded-xl border border-white/10 bg-surface p-3">
            <h2 className="mb-2 text-[13px] font-bold text-slate-300">月別成績</h2>
            <div className="space-y-1.5">
              {bankroll.by_month.map((m) => (
                <div key={m.month} className="flex items-center justify-between text-[12px]">
                  <span className="num text-slate-300">{m.month}</span>
                  <span className="num text-slate-500">n={m.n}</span>
                  <span className="num font-bold text-slate-100">{formatPct(m.roi_pct)}</span>
                </div>
              ))}
            </div>
          </section>
        </>
      ) : (
        <section className="rounded-xl border border-white/10 bg-surface p-3">
          <h2 className="mb-1 text-[13px] font-bold text-gold">{bankroll.backtest_reference.label}</h2>
          <p className="text-[12px] text-slate-400">{bankroll.backtest_reference.note}</p>
          <p className="mt-2 text-[11px] text-slate-500">出典: {bankroll.backtest_reference.source}</p>
        </section>
      )}
    </div>
  );
}
