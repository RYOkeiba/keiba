import { View, Rows, panels, count } from "../components/RebuildViewKit";
import EvolutionHistory from "./EvolutionHistory";
export default function Evolution({ data, evolution = data?.evolution, alphaFactory = data?.alpha_factory }) {
  const generations = Array.isArray(evolution?.generations) ? evolution.generations : [];
  const survivors = Array.isArray(alphaFactory?.survivors) ? alphaFactory.survivors : [];
  return <View title="進化の記録" intro="検証の結果と探索の状態を表示します。本番採用の判定とは別です。">
    <section className={panels} data-testid="alpha-factory"><h2 className="mb-2 font-bold">アルファ工場</h2>
      <Rows values={[["状態", alphaFactory?.execution ?? "未確認"], ["候補数", count(alphaFactory?.n_hypotheses)], ["生存数", count(alphaFactory?.n_survivors)], ["直近の実行", alphaFactory?.last_run_at ?? "—"]]} />
      {survivors.length > 0 && <ul className="mt-2 text-sm">{survivors.map((s,i) => <li key={i} data-testid="alpha-survivor">{[s.rule, s.filter, s.n].filter(v => v != null).join(" · ")}</li>)}</ul>}
    </section>
    <EvolutionHistory />
    <section className={panels}><h2 className="font-bold">世代別の記録</h2>{!generations.length ? <p>世代データ未確認</p> : <ul className="divide-y divide-white/10">{generations.map((g,i) => <li key={i} className="py-2 text-sm"><strong>{g.heading}</strong> <span>{g.judgment}</span>{g.excerpt && <p className="text-slate-400">{g.excerpt}</p>}</li>)}</ul>}</section>
    {[["有効なスキル", evolution?.active_skills], ["封印したスキル", evolution?.sealed_skills], ["次の作業", evolution?.todo]].map(([title, items]) => <section key={title} className={panels}><h2 className="font-bold">{title}</h2>{Array.isArray(items) && items.length > 0 ? <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{items.map((x,i) => <li key={i}>{typeof x === "string" ? x : [x.title,x.description].filter(Boolean).join("：")}</li>)}</ul> : <p className="text-slate-400">—</p>}</section>)}
  </View>;
}
