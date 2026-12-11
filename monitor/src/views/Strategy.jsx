import { useState } from "react";
import { View, Rows, panels, count, useViewFile, FileStatus } from "../components/RebuildViewKit";
export default function Strategy() {
  const { status, value: v } = useViewFile("strategy_backtest.json");
  const [name, setName] = useState("");
  const list = Array.isArray(v?.strategies) ? v.strategies : [];
  const selected = list.find(s => s.name === name) ?? list[0];
  const metrics = Object.entries(selected?.metrics ?? {}).filter(([,value]) => typeof value === "number" || typeof value === "string");
  return <View title="戦略の比較" intro="過去データでの検証結果です。実運用の成績ではありません。">
    {status !== "ready" ? <FileStatus status={status} /> : <>
      <section className={panels}><h2 className="mb-2 font-bold">検証対象</h2><Rows values={[["評価済みレース", count(v?.evaluated_races)], ["評価窓", count(v?.windows)], ["データ更新", v?.meta?.generated_at]]} /></section>
      <section className={panels}><h2 className="font-bold">戦略別メトリクス</h2>{!selected ? <p>戦略データ未着</p> : <>
        <label className="block py-2 text-sm">戦略 <select className="max-w-full rounded bg-navy p-2" value={selected.name} onChange={e => setName(e.target.value)}>{list.map(x => <option key={x.name} value={x.name}>{x.label || x.name}</option>)}</select></label>
        <Rows values={metrics.map(([k, n]) => [k, typeof n === "number" ? n.toLocaleString("ja-JP", { maximumFractionDigits: 3 }) : n])} />
      </>}</section>
      <section className={panels}><h2 className="font-bold">評価窓</h2><ul className="divide-y divide-white/10">{(v?.fits ?? []).map((x,i) => <li key={i} className="py-2 text-sm">学習 {x.train_end ?? "—"} まで · 評価 {x.test_end ?? "—"} まで · {count(x.test_races)}件</li>)}</ul></section>
    </>}
  </View>;
}
