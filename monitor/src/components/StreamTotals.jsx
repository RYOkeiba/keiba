import { formatYen } from "../lib/format";

function Money({ value }) {
  return <>{Number.isFinite(value) ? formatYen(value) : "—"}</>;
}

function TotalsCard({ title, totals, status, showRates = false }) {
  const count = totals?.n_races;
  const stake = totals?.total_stake;
  const payout = totals?.total_payout;
  const hasRates = showRates && Number.isFinite(stake) && stake > 0 && Number.isFinite(payout);
  const pct = (n) => `${(n * 100).toFixed(1)}%`;
  return (
    <article className="rounded-lg border border-white/10 bg-surface p-3">
      <h3 className="text-sm font-bold text-slate-200">{title}</h3>
      {status && <p className="mt-1 text-xs text-slate-400">{status}</p>}
      <dl className="mt-2 grid grid-cols-2 gap-x-2 gap-y-1 text-xs text-slate-300">
        <dt>仮想投資</dt><dd className="text-right"><Money value={stake} /></dd>
        <dt>仮想払戻</dt><dd className="text-right"><Money value={payout} /></dd>
        <dt>仮想損益</dt><dd className="text-right"><Money value={totals?.net_profit} /></dd>
        <dt>精算件数</dt><dd className="text-right">{Number.isInteger(count) ? `${count}件` : "—"}</dd>
        {showRates && <>
          <dt>回収率</dt><dd className="text-right">{hasRates ? pct(payout / stake) : "—"}</dd>
          <dt>ROI（損益率）</dt><dd className="text-right">{hasRates ? pct((payout - stake) / stake) : "—"}</dd>
        </>}
      </dl>
    </article>
  );
}

export default function StreamTotals({ streams, localScheduled = false }) {
  if (!streams) return null;
  const local = streams.LOCAL;
  const hasSettledLocal = Number.isInteger(local?.n_races) && local.n_races > 0;
  const localStatus = hasSettledLocal ? "仮想・参考集計" : localScheduled ? "地方の精算データ未確認" : "地方データ未確認";
  return (
    <section aria-label="中央・地方の仮想収支" className="space-y-2 px-4 pt-4">
      <h2 className="text-sm font-bold text-gold">中央・地方の仮想収支</h2>
      <TotalsCard title="中央（JRA）" totals={streams.JRA} showRates />
      <TotalsCard title="地方" totals={hasSettledLocal ? local : null} status={localStatus} showRates />
      <TotalsCard title="合計" totals={hasSettledLocal ? streams.combined : null} status={hasSettledLocal ? null : "地方の精算確認後に表示"} />
    </section>
  );
}
