import { View, Rows, panels, count, useViewFile, FileStatus } from "../components/RebuildViewKit";
function LocalCycle() {
  const { status, value: record } = useViewFile("local_cycle_heartbeat.json");
  const stamp = typeof record?.finished_at === "string" ? Date.parse(record.finished_at) : NaN;
  const jst = new Date(Date.now() + 9 * 3600000);
  const hour = jst.getUTCHours();
  const lag = (Date.now() - stamp) / 60000;
  const fresh = Number.isFinite(lag) && lag >= 0 && lag <= 75;
  const result = { success: "成功", degraded: "未完了あり", deferred: "次回へ延期", failed: "失敗" }[record?.result] ?? "未確認";
  const run = /^[1-9]\d*$/.test(String(record?.run_id ?? "")) ? record.run_id : null;
  return <section className={panels}><h2 className="mb-2 font-bold">地方 / GitHub Actions（仮想）</h2>
    {status !== "ready" || !Number.isFinite(stamp) ? <p className="text-sm text-amber-300">実行ハートビート未確認</p> : <>
      <Rows values={[[ "最終実行", record.finished_at ], [ "結果", result ],
        [ "監視", fresh ? "着信あり" : hour >= 10 && hour <= 22 ? "実行記録が古い" : "予定時間帯外／記録が古い" ],
        [ "期限内証跡追加", count(record?.counts?.verified) ], [ "仮想精算", count(record?.counts?.settled) ]]} />
      {run && <a className="text-sm text-sky-300" href={`https://github.com/RYOkeiba/keiba/actions/runs/${run}`}>実行記録 #{run}</a>}
      {Array.isArray(record?.issues) && record.issues.length > 0 &&
        <ul className="mt-2 list-disc pl-5 text-sm">{record.issues.map((text,i)=><li key={i}>{String(text)}</li>)}</ul>}
    </>}
  </section>;
}

export default function Ops() {
  const { status, value: v } = useViewFile("ops_status.json");
  return <View title="運用状況" intro="表示中の記録と実行の完了を区別します。">
    <LocalCycle />
    {status !== "ready" ? <FileStatus status={status} /> : <>
      <section className={panels}><h2 className="mb-2 font-bold">運用記録</h2><Rows values={[["記録時刻", v?.generated_at], ["記録コミット", v?.generated_commit?.slice(0, 12)], ["台帳件数", count(v?.data?.ledger_entries)], ["公開データ", v?.data?.release]]} /></section>
      <section className={panels}><h2 className="font-bold">監査・保留条件</h2><ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{(v?.gates ?? []).map((x,i) => <li key={i}>{x}</li>)}</ul></section>
      <section className={panels}><h2 className="font-bold">担当と稼働状況</h2><ul className="divide-y divide-white/10">{(v?.ai ?? []).map((x,i) => <li key={i} className="py-2 text-sm">{x.name} · {x.role} · {x.state}</li>)}</ul></section>
      <section className={panels}><h2 className="font-bold">障害・申し送り</h2><ul className="divide-y divide-white/10">{(v?.incidents ?? []).map((x,i) => <li key={i} className="py-2 text-sm">{x.what} · {x.status}</li>)}</ul></section>
    </>}
  </View>;
}

