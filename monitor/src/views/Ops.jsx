import { View, Rows, panels, count, useViewFile, FileStatus } from "../components/RebuildViewKit";
export default function Ops() {
  const { status, value: v } = useViewFile("ops_status.json");
  return <View title="運用状況" intro="表示中の記録と実行の完了を区別します。">
    {status !== "ready" ? <FileStatus status={status} /> : <>
      <section className={panels}><h2 className="mb-2 font-bold">運用記録</h2><Rows values={[["記録時刻", v?.generated_at], ["記録コミット", v?.generated_commit?.slice(0, 12)], ["台帳件数", count(v?.data?.ledger_entries)], ["公開データ", v?.data?.release]]} /></section>
      <section className={panels}><h2 className="font-bold">監査・保留条件</h2><ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{(v?.gates ?? []).map((x,i) => <li key={i}>{x}</li>)}</ul></section>
      <section className={panels}><h2 className="font-bold">担当と稼働状況</h2><ul className="divide-y divide-white/10">{(v?.ai ?? []).map((x,i) => <li key={i} className="py-2 text-sm">{x.name} · {x.role} · {x.state}</li>)}</ul></section>
      <section className={panels}><h2 className="font-bold">障害・申し送り</h2><ul className="divide-y divide-white/10">{(v?.incidents ?? []).map((x,i) => <li key={i} className="py-2 text-sm">{x.what} · {x.status}</li>)}</ul></section>
    </>}
  </View>;
}
