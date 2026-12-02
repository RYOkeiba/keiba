import { useEffect, useState } from "react";

function Card({ title, children }) {
  return (
    <section className="mx-3 mt-3 rounded-xl border border-white/10 bg-white/5 p-3">
      <h2 className="mb-2 text-[12px] font-bold text-emerald">{title}</h2>
      {children}
    </section>
  );
}

export default function OpsTab() {
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    fetch(`${import.meta.env.BASE_URL}ops_status.json`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(setD)
      .catch((e) => setErr(e.message));
  }, []);
  if (err) return <p className="p-6 text-center text-coral">運用状況の読み込みに失敗: {err}</p>;
  if (!d) return <p className="p-6 text-center text-slate-500">読み込み中...</p>;
  const c = d.tasks.counts;
  return (
    <div className="pb-4">
      <Card title="区分（混同しない）">
        <ul className="space-y-1 text-[11px] text-slate-300">
          <li>実績: {d.labels.actual}</li>
          <li>仮想: {d.labels.virtual}</li>
          <li>推定: {d.labels.estimate}</li>
        </ul>
      </Card>
      <Card title="システム・戦略">
        <p className="text-[11px] text-slate-300">
          {d.strategy.engine} / 戦略 {d.strategy.strategies} 本 / 基準 {d.strategy.baseline}（仮想回収率{" "}
          {d.strategy.baseline_roi_virtual?.toFixed(1)}%、{d.strategy.backtest_races}R）
        </p>
        <p className="mt-1 text-[10px] text-slate-500">
          版: {d.generated_commit} / {new Date(d.generated_at).toLocaleString("ja-JP")}
        </p>
      </Card>
      <Card title="データ">
        <p className="text-[11px] text-slate-300">
          Release {d.data.release} / 使用可 重賞 {d.data.usable_graded_races}R / 仮説台帳 {d.data.ledger_entries} 件
        </p>
      </Card>
      <Card title="開発進捗">
        <p className="text-[11px] text-slate-300">
          {Object.entries(c).map(([k, v]) => `${k}: ${v}`).join(" / ")}
        </p>
        <ul className="mt-2 space-y-1">
          {d.tasks.unfinished.map((t) => (
            <li key={t.id} className="text-[10px] text-slate-400">
              <span className="num text-slate-200">{t.id}</span> [{t.status}] {t.title}
            </li>
          ))}
        </ul>
      </Card>
      <Card title="AIの役割と稼働">
        <ul className="space-y-1 text-[11px] text-slate-300">
          {d.ai.map((a) => (
            <li key={a.name}>
              <b>{a.name}</b>: {a.role}（{a.state}）
            </li>
          ))}
        </ul>
      </Card>
      <Card title="障害・復旧履歴">
        <ul className="space-y-1 text-[11px] text-slate-300">
          {d.incidents.map((i) => (
            <li key={i.id}>
              {i.what} → {i.status} <span className="text-slate-500">({i.ref})</span>
            </li>
          ))}
        </ul>
      </Card>
      <Card title="ゲート・制約">
        <ul className="list-disc space-y-1 pl-4 text-[11px] text-slate-300">
          {d.gates.map((g) => (
            <li key={g}>{g}</li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
