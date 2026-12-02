import { useEffect, useMemo, useState } from "react";
import { formatYen, formatPct } from "../lib/format";

const pad = n => String(n).padStart(2, "0");
const monthKey = (y, m) => y + "-" + pad(m);
const amountClass = n => n > 0 ? "text-emerald" : n < 0 ? "text-coral" : "text-slate-300";
const signed = n => (n > 0 ? "+" : "") + formatYen(n);

export function summarize(rows) {
  const total = rows.reduce((a, r) => ({
    races: a.races + 1, invest: a.invest + r.invest,
    return: a.return + r.return, pnl: a.pnl + r.pnl,
  }), { races: 0, invest: 0, return: 0, pnl: 0 });
  return { ...total, roi: total.invest ? Math.round(total.return / total.invest * 1000) / 10 : null };
}

function SummaryRow({ label, row }) {
  return <tr className="border-b border-white/10">
    <th scope="row" className="p-2 text-left">{label}</th>
    <td className="p-2">{row.races}</td>
    <td className="p-2">{formatYen(row.invest)}</td>
    <td className="p-2">{formatYen(row.return)}</td>
    <td className={"p-2 " + amountClass(row.pnl)}>{signed(row.pnl)}</td>
    <td className="p-2">{formatPct(row.roi)}</td>
  </tr>;
}

function Calendar({ races }) {
  const sorted = useMemo(() => [...races].sort((a,b) => a.date.localeCompare(b.date)), [races]);
  const first = sorted[0].date.slice(0,7), last = sorted.at(-1).date.slice(0,7);
  const [month, setMonth] = useState(last);
  const [selected, setSelected] = useState(sorted.at(-1).date);
  const [year, m] = month.split("-").map(Number);
  const days = new Date(Date.UTC(year,m,0)).getUTCDate();
  const start = new Date(Date.UTC(year,m-1,1)).getUTCDay();
  const groups = useMemo(() => {
    const map = new Map();
    for (const r of sorted) {
      if (!map.has(r.date)) map.set(r.date, []);
      map.get(r.date).push(r);
    }
    return map;
  }, [sorted]);
  const monthly = summarize(sorted.filter(r => r.date.startsWith(month)));
  const selectedRows = groups.get(selected) || [];
  function change(next) {
    if (next < first || next > last) return;
    setMonth(next);
    setSelected("");
  }
  function move(delta) {
    const d = new Date(Date.UTC(year,m-1+delta,1));
    change(monthKey(d.getUTCFullYear(),d.getUTCMonth()+1));
  }
  const years = Array.from({length: Number(last.slice(0,4))-Number(first.slice(0,4))+1},(_,i)=>Number(first.slice(0,4))+i);
  function changeYear(y) {
    const next = monthKey(Number(y),m);
    change(next < first ? first : next > last ? last : next);
  }
  return <section data-testid="payout-calendar" className="rounded-xl border border-white/10 bg-surface p-3">
    <h2 className="text-[13px] font-bold text-gold">月別収支カレンダー</h2>
    <div className="mt-3 flex flex-wrap items-center justify-between gap-1">
      <button type="button" aria-label="前月" disabled={month===first} onClick={()=>move(-1)} className="rounded border border-white/20 px-2 py-2 disabled:opacity-30">‹</button>
      <select aria-label="年" value={year} onChange={e=>changeYear(e.target.value)} className="rounded bg-surface-light p-2 text-slate-100">{years.map(y=><option key={y} value={y}>{y}年</option>)}</select>
      <select aria-label="月" value={m} onChange={e=>change(monthKey(year,Number(e.target.value)))} className="rounded bg-surface-light p-2 text-slate-100">{Array.from({length:12},(_,i)=>i+1).filter(n=>monthKey(year,n)>=first&&monthKey(year,n)<=last).map(n=><option key={n} value={n}>{n}月</option>)}</select>
      <button type="button" aria-label="翌月" disabled={month===last} onClick={()=>move(1)} className="rounded border border-white/20 px-2 py-2 disabled:opacity-30">›</button>
    </div>
    <p data-testid="payout-month-total" className="my-3 text-xs text-slate-300">{monthly.races}R / 投資 {formatYen(monthly.invest)} / 払戻 {formatYen(monthly.return)} / 損益 <span className={amountClass(monthly.pnl)}>{signed(monthly.pnl)}</span></p>
    <div className="grid grid-cols-7 gap-0.5">
      {["日","月","火","水","木","金","土"].map(d=><div key={d} className="text-center text-xs text-slate-400">{d}</div>)}
      {Array.from({length:start},(_,i)=><div key={"blank"+i}/>)}
      {Array.from({length:days},(_,i)=>{
        const date=month+"-"+pad(i+1), rows=groups.get(date)||[], s=summarize(rows);
        return <button key={date} type="button" data-testid={"payout-day-"+date} aria-label={date+" "+s.races+"レース 損益 "+signed(s.pnl)} aria-pressed={selected===date} onClick={()=>setSelected(date)} className={"min-w-0 min-h-[54px] rounded border p-0.5 text-center "+(selected===date?"border-gold bg-white/10":"border-white/10")+" "+(rows.length?amountClass(s.pnl):"text-slate-500")}>
          <span className="block text-xs">{i+1}</span>
          <span className="block text-[10px]">{rows.length?rows.length+"R":"—"}</span>
          {rows.length>0&&<span className="block break-all text-[9px] leading-tight">{signed(s.pnl)}</span>}
        </button>;
      })}
    </div>
    <div className="mt-3" aria-live="polite">
      <h3 className="text-sm font-bold text-slate-200">{selected?selected+" の明細":"日付を選択してください"}</h3>
      {selected && (selectedRows.length ? <div className="mt-2 overflow-x-auto"><table data-testid="payout-day-detail" className="w-full whitespace-nowrap text-right text-xs">
        <thead><tr className="text-slate-400"><th className="p-1 text-left">レース名</th><th className="p-1">投資</th><th className="p-1">払戻</th><th className="p-1">損益</th></tr></thead>
        <tbody>{selectedRows.map((r,i)=><tr key={i} className="border-t border-white/10"><th scope="row" className="p-1 text-left">{r.name}</th><td className="p-1">{formatYen(r.invest)}</td><td className="p-1">{formatYen(r.return)}</td><td className={"p-1 "+amountClass(r.pnl)}>{signed(r.pnl)}</td></tr>)}</tbody>
      </table></div>:<p className="mt-1 text-xs text-slate-400">対象レースなし</p>)}
    </div>
  </section>;
}

export default function PayoutHistory() {
  const [data,setData]=useState(null);
  const [error,setError]=useState(false);
  useEffect(()=>{
    const controller=new AbortController();
    fetch(import.meta.env.BASE_URL+"payout-f-history.json",{signal:controller.signal})
      .then(r=>{if(!r.ok)throw Error("HTTP "+r.status);return r.json();})
      .then(d=>{if(!Array.isArray(d.races)||!d.races.length||!Array.isArray(d.years)||!d.total)throw Error("invalid history");setData(d);})
      .catch(e=>{if(e.name!=="AbortError")setError(true);});
    return ()=>controller.abort();
  },[]);
  return <div data-testid="payout-history" className="space-y-4">
    <section className="rounded-xl border border-gold/30 bg-surface p-3">
      <h2 className="text-sm font-bold text-gold">長期収支（2020年〜）</h2>
      <p className="mt-1 text-xs font-bold text-slate-200">人気近似によるシミュレーション収支</p>
      <p className="mt-1 text-xs text-slate-400">AI予想の実戦績とは別。案F（ワイド梯子・固定配分）、1レース1万円。</p>
      {error?<p role="alert" className="mt-3 text-coral text-xs">長期収支データを読み込めませんでした。</p>:!data?<p className="mt-3 text-xs text-slate-400">読み込み中…</p>:<>
        <p className="mt-2 text-xs text-slate-400">{data.meta.marks} / {data.meta.source} / {data.races.reduce((latest, race) => race.date > latest ? race.date : latest, "")}まで</p>
        <div className="mt-3 overflow-x-auto" tabIndex={0} aria-label="年別収支表（横スクロール可）">
          <table data-testid="payout-year-table" className="w-full whitespace-nowrap text-right text-xs">
            <thead><tr className="text-slate-400">{["年","レース数","投資","払戻","損益","回収率"].map(h=><th scope="col" key={h} className="p-2">{h}</th>)}</tr></thead>
            <tbody>{data.years.map(r=><SummaryRow key={r.year} label={r.year} row={r}/>)}</tbody>
            <tfoot className="font-bold"><SummaryRow label="合計" row={data.total}/></tfoot>
          </table>
        </div>
      </>}
    </section>
    {data&&<Calendar races={data.races}/>}
  </div>;
}
