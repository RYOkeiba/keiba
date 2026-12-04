import { useState } from "react";
import { View, Rows, panels, money, pct, count, useViewFile, FileStatus } from "../components/RebuildViewKit";
import { hitKindOf, torigamiAnalysis } from "../lib/ticketFormat";

const ledgerStatus = { settled: "精算済み", pending: "未確定", superseded: "旧版", unverifiable: "未確認", conflict: "同版の競合", quarantined: "隔離" };
function StreamTotals({ streams }) {
  const local = streams?.LOCAL;
  const verified = Number.isInteger(local?.n_races) && local.n_races > 0 && Array.isArray(local.ledger);
  const cards = [["中央（JRA）", streams?.JRA, true], ["地方", verified ? local : null, true], ["合計", verified ? streams?.combined : null, false]];
  return <div className="grid gap-2 sm:grid-cols-3">{cards.map(([title, row, rates]) => {
    const rate = Number.isFinite(row?.total_stake) && row.total_stake > 0 && Number.isFinite(row?.total_payout)
      ? row.total_payout / row.total_stake * 100 : null;
    const items = [["仮想投資", money(row?.total_stake)], ["仮想払戻", money(row?.total_payout)], ["仮想損益", money(row?.net_profit)], ["精算件数", count(row?.n_races)]];
    if (rates) items.push(["回収率", pct(rate)], ["ROI（損益率）", pct(rate === null ? null : rate - 100)]);
    return <article className={panels} key={title}><h2 className="mb-2 font-bold">{title}</h2>{!row && <p className="mb-2 text-xs text-slate-400">精算データ未確認</p>}<Rows values={items} /></article>;
  })}</div>;
}
function PayoutCalendar() {
  const [month, setMonth] = useState("");
  const { status, value } = useViewFile("payout-f-history.json");
  const rows = Array.isArray(value?.races) ? value.races : [];
  const months = [...new Set(rows.map(r => r.date?.slice(0, 7)).filter(x => /^\d{4}-\d{2}$/.test(x)))].sort().reverse();
  const selected = months.includes(month) ? month : months[0];
  return <section className={panels} aria-label="払戻カレンダー"><h2 className="font-bold">払戻カレンダー</h2>
    <p className="mb-2 text-xs text-slate-400">中央のみ・過去の仮想シミュレーション</p>
    {status !== "ready" ? <FileStatus status={status} /> : !selected ? <p>表示対象なし</p> : <>
      <label className="text-sm">表示月 <select className="rounded bg-navy p-2" value={selected} onChange={e => setMonth(e.target.value)}>{months.map(m => <option key={m}>{m}</option>)}</select></label>
      <ul className="mt-3 divide-y divide-white/10">{rows.filter(r => r.date?.startsWith(selected)).map((r, i) => <li key={r.date + ":" + r.name + ":" + i} className="flex flex-wrap justify-between gap-2 py-2 text-sm"><span>{r.date} {r.name}</span><span>{money(r.return)}</span></li>)}</ul>
    </>}
  </section>;
}
function HitSummary({ data }) {
  const races = Array.isArray(data?.results) ? data.results : [];
  const kinds = { hit: 0, torigami: 0, miss: 0 };
  const torigami = [];
  for (const race of races) {
    const kind = hitKindOf(race);
    if (!kind) continue;
    kinds[kind] += 1;
    if (kind === "torigami") {
      const ana = torigamiAnalysis(race);
      if (ana) torigami.push({ race, ana });
    }
  }
  const settled = kinds.hit + kinds.torigami + kinds.miss;
  if (settled === 0) return null;
  torigami.sort((a, b) => String(b.race.post_time ?? "").localeCompare(String(a.race.post_time ?? "")));
  const shiftText = (ana) => ana.shift.possible
    ? `${ana.shift.from_label} から ${ana.shift.to_label} へ ${money(ana.shift.amount)} 移すと払戻 ${money(ana.shift.payout_after)} で回避できた`
    : ana.shift.single
      ? `的中1点のみ。この買い目に ${money(ana.shift.needed_stake)} あれば同額まで戻った（実際 ${money(ana.shift.actual_stake)}）`
      : `的中買い目内の組み替えでは最大 ${money(ana.shift.max_payout ?? ana.payout)} までで回避不可`;
  return <section className={panels} aria-label="的中とトリガミの分析"><h2 className="font-bold">的中とトリガミの分析</h2>
    <p className="mt-1 text-sm text-slate-300">精算済み {settled} 件 · 的中 {kinds.hit} 件 · トリガミ {kinds.torigami} 件 · 不的中 {kinds.miss} 件</p>
    <p className="text-xs text-slate-400">トリガミ = 的中したが払戻が投資額に届かなかったレース。落としどころは確定オッズによる事後試算です。</p>
    {torigami.length === 0 ? <p className="mt-2 text-sm text-slate-400">トリガミはありません</p> : <ul className="mt-2 divide-y divide-white/10">{torigami.map(({ race, ana }) => <li key={(race.stream_id ?? "") + ":" + race.race_id} className="py-2 text-sm">
      <p className="font-medium">{race.race_date} {race.basho ?? ""}{race.race_number ? race.race_number + "R" : ""} {race.race_name}</p>
      <p className="text-slate-400">回収率 {ana.roi_pct}% · 不足 {money(ana.shortfall)} · 的中: {ana.hits.map(h => `${h.label}（${money(h.amount)} × ${h.odds}）`).join("、")}</p>
      <p className="text-amber-200/90">落としどころ: {shiftText(ana)}</p>
    </li>)}</ul>}
  </section>;
}
export default function Bankroll({ data, streams = data?.streams }) {
  const ledger = Array.isArray(streams?.LOCAL?.ledger) ? streams.LOCAL.ledger : [];
  return <View title="仮想収支" intro="中央と地方を分けて表示します。実際の投票は行いません。">
    <StreamTotals streams={streams} />
    <HitSummary data={data} />
    <section className={panels} aria-label="地方精算台帳"><h2 className="font-bold">地方精算台帳</h2>
      {!ledger.length ? <p className="text-sm text-slate-400">台帳データ未着</p> : <ul className="mt-2 divide-y divide-white/10">{ledger.map((row, i) => <li key={row.race_id + ":" + row.result_version + ":" + i} className="py-2 text-sm">
        <p className="break-all font-medium">{row.race_name || row.race_id} · 版 {row.result_version ?? "—"}</p>
        <p className="text-slate-400">{ledgerStatus[row.status] ?? "状態未確認"}{row.status === "settled" ? " · 仮想払戻 " + money(row.payout) : ""}</p>
        {Array.isArray(row.reasons) && row.reasons.length > 0 && <p className="text-slate-400">{row.reasons.join("・")}</p>}
      </li>)}</ul>}
    </section>
    <PayoutCalendar />
  </View>;
}
