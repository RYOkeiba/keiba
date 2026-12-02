import { useEffect, useMemo, useState } from "react";
import { formatPct, formatYen } from "../lib/format";
import CumulativeChart from "../components/CumulativeChart";

const TYPE_LABEL = { tansho: "単勝", fukusho: "複勝", umaren: "馬連", wide: "ワイド", fuku3: "三連複" };
const GROUPS = [
  ["現行 V1", (n) => n === "V1"],
  ["◎複勝（再設計）", (n) => n === "V1_FUKU" || n.startsWith("FUKU_")],
  ["トリガミ回避（ダッチング）", (n) => n.startsWith("SAFE")],
  ["BOX・単勝", (n) => ["UMAREN_BOX4", "WIDE_BOX4", "TRIO_BOX5", "WIN_SPLIT3"].includes(n)],
  ["ポートフォリオ", (n) => ["PORTFOLIO", "ODDS_LINK"].includes(n)],
  ["期待値選別", (n) => n.startsWith("EV_")],
  ["資金配分", (n) => n.startsWith("ALLOC_")],
];

function Cell({ children, tone }) {
  return <td className={`num whitespace-nowrap px-1.5 py-1.5 text-right ${tone || "text-slate-200"}`}>{children}</td>;
}

function pct(v) {
  return v === null || v === undefined ? "---" : formatPct(v, 1);
}

function Compare({ strategies, selected, onSelect }) {
  const rows = [...strategies].sort((a, b) => b.metrics.roi - a.metrics.roi);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[11px]">
        <thead className="text-slate-400">
          <tr>
            {["戦略", "回収率", "純損益", "的中率", "元本回収", "トリガミ", "全損", "最大連敗", "最大DD", "◎依存", "◎凡走時", "見送り"].map((h) => (
              <th key={h} scope="col" className="whitespace-nowrap px-1.5 py-1.5 text-right first:text-left">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ name, metrics: m }) => (
            <tr
              key={name}
              onClick={() => onSelect(name)}
              className={`cursor-pointer border-t border-white/10 ${name === selected ? "bg-emerald/10" : ""} ${name === "V1" ? "font-bold" : ""}`}
            >
              <td className="whitespace-nowrap px-1.5 py-1.5 text-left text-slate-100">{name}</td>
              <Cell tone={m.roi >= 100 ? "text-emerald" : "text-coral"}>{formatPct(m.roi, 1)}</Cell>
              <Cell tone={m.net >= 0 ? "text-emerald" : "text-coral"}>{formatYen(m.net)}</Cell>
              <Cell>{pct(m.hit_rate)}</Cell>
              <Cell>{pct(m.principal_recovery_rate)}</Cell>
              <Cell>{pct(m.torigami_rate)}</Cell>
              <Cell>{pct(m.total_loss_rate)}</Cell>
              <Cell>{m.max_losing_streak}</Cell>
              <Cell>{formatYen(m.max_drawdown)}</Cell>
              <Cell>{pct(m.honmei_dependency)}</Cell>
              <Cell>{pct(m.roi_when_honmei_flops)}</Cell>
              <Cell>{pct(m.skip_rate)}</Cell>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Detail({ strategy }) {
  const m = strategy.metrics;
  const series = m.equity.map((v, i) => ({ cumulative_profit: v, label: `${i + 1}戦目` }));
  return (
    <section className="space-y-2 rounded-xl border border-white/10 bg-surface p-3">
      <h3 className="text-[13px] font-bold text-gold">{strategy.name}: {strategy.label}</h3>
      <p className="text-[11px] text-slate-400">
        {m.races}レース / 投資 {formatYen(m.stake)} / 払戻 {formatYen(m.payout)} / 純損益 {formatYen(m.net)} / 回収率 {formatPct(m.roi, 1)}
        （95%区間 {formatPct(m.roi_ci95[0], 0)}〜{formatPct(m.roi_ci95[1], 0)}）
      </p>
      <div className="rounded-lg border border-white/10 bg-surface-light p-2">
        <div className="text-[11px] font-bold text-slate-300">累積損益（運用資金の推移 初期{formatYen(m.final_bankroll - m.net)}→{formatYen(m.final_bankroll)}）</div>
        <CumulativeChart series={series} />
      </div>
      <div>
        <div className="text-[11px] font-bold text-slate-300">券種別成績</div>
        <table className="mt-1 w-full text-[11px]">
          <thead className="text-slate-400"><tr><th className="text-left">券種</th><th className="text-right">投資</th><th className="text-right">払戻</th><th className="text-right">回収率</th></tr></thead>
          <tbody>
            {Object.entries(m.by_ticket_type).map(([k, v]) => (
              <tr key={k} className="border-t border-white/10">
                <td className="py-1">{TYPE_LABEL[k] || k}</td>
                <td className="num text-right">{formatYen(v.stake)}</td>
                <td className="num text-right">{formatYen(v.payout)}</td>
                <td className="num text-right">{pct(v.roi)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-[11px] text-slate-400">
        購入判断: 全レース購入（見送り不可）。{m.ev_fallback_races > 0
          ? `閾値を満たす買い目が無く、期待値上位3点にフォールバックしたレース ${m.ev_fallback_races}件（見送りの代わり）。`
          : "閾値フォールバックなし。"}
      </p>
      <div>
        <div className="text-[11px] font-bold text-slate-300">直近の買い目（金額・推定確率・推定オッズ・期待値・実払戻）</div>
        <div className="mt-1 space-y-2">
          {[...strategy.recent_races].reverse().slice(0, 5).map((r) => (
            <div key={r.race_id} className="rounded-lg border border-white/10 bg-surface-light p-2 text-[11px]">
              <div className="text-slate-200">{r.race_date} {r.name} — 投資 {formatYen(r.stake)} / 払戻 {formatYen(r.payout)}</div>
              <div className="text-slate-500">印 {Object.entries(r.marks).map(([k, u]) => `${k}${u}`).join(" ")} / 結果 {r.top3.join("-")}</div>
              <div className="overflow-x-auto">
                <table className="mt-1 w-full">
                  <thead className="text-slate-500"><tr><th className="text-left">券種</th><th className="text-left">馬番</th><th className="text-right">金額</th><th className="text-right">推定確率</th><th className="text-right">推定オッズ</th><th className="text-right">期待値</th><th className="text-right">払戻</th></tr></thead>
                  <tbody>
                    {r.tickets.map((t, i) => (
                      <tr key={i} className={t.payout > 0 ? "text-emerald" : "text-slate-300"}>
                        <td>{TYPE_LABEL[t.type] || t.type}</td>
                        <td>{t.numbers.join("-")}</td>
                        <td className="num text-right">{formatYen(t.amount)}</td>
                        <td className="num text-right">{pct((t.p ?? 0) * 100)}</td>
                        <td className="num text-right">{t.est_odds ?? "---"}</td>
                        <td className="num text-right">{t.ev !== undefined ? `${(t.ev * 100).toFixed(0)}%` : "---"}</td>
                        <td className="num text-right">{formatYen(t.payout)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function Accuracy({ data }) {
  const cal = data.calibration;
  return (
    <section className="space-y-2 rounded-xl border border-white/10 bg-surface p-3">
      <h3 className="text-[13px] font-bold text-gold">予想精度（印）と馬券効率は別に評価</h3>
      <p className="text-[11px] text-slate-400">印は確率モデル上位5頭の市場印（代理）。印の好走と馬券の的中は別の指標です。</p>
      <table className="w-full text-[11px]">
        <thead className="text-slate-400"><tr><th className="text-left">印</th><th className="text-right">勝率</th><th className="text-right">連対率</th><th className="text-right">3着内率</th></tr></thead>
        <tbody>
          {Object.entries(data.marks).map(([k, v]) => (
            <tr key={k} className="border-t border-white/10"><td className="py-1">{k}</td>
              <td className="num text-right">{pct(v.win_rate)}</td><td className="num text-right">{pct(v.top2_rate)}</td><td className="num text-right">{pct(v.top3_rate)}</td></tr>
          ))}
        </tbody>
      </table>
      <p className="text-[11px] text-slate-300">
        確率校正: 勝者の対数損失 モデル {cal.win_logloss_model.toFixed(4)} / 市場 {cal.win_logloss_market.toFixed(4)}（低いほど良い）、
        上位3頭の順序の対数尤度 モデル {cal.top3_loglik_model.toFixed(3)} / 市場 {cal.top3_loglik_market.toFixed(3)}（高いほど良い）、ECE {cal.ece.toFixed(4)}（{cal.races}レース）
      </p>
      <div className="text-[11px] text-slate-400">
        窓ごとの当てはめ: {data.fits.map((f) => `〜${f.test_end} α=${f.alpha} λ=${f.lambda}（学習${f.train_races}/評価${f.test_races}）`).join(" ／ ")}
      </div>
    </section>
  );
}

export default function StrategyTab() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [selected, setSelected] = useState("V1");
  useEffect(() => {
    fetch("./strategy_backtest.json", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(setData)
      .catch((e) => setError(String(e)));
  }, []);
  const byName = useMemo(() => Object.fromEntries((data?.strategies || []).map((s) => [s.name, s])), [data]);
  if (error) return <p className="py-6 text-center text-[12px] text-slate-500">戦略比較データを読み込めません（{error}）。</p>;
  if (!data) return <p className="py-6 text-center text-[12px] text-slate-500">読み込み中…</p>;
  const sel = byName[selected] || data.strategies[0];
  return (
    <div className="space-y-3 pb-24">
      <section className="rounded-xl border border-gold/30 bg-gold/5 p-3 text-[11px] text-slate-300">
        <h2 className="text-[13px] font-bold text-gold">戦略比較（仮想運用・暫定）</h2>
        <p className="mt-1">過去の実績（実運用の印・遡及精算）とは別枠です。実際の馬券購入ではなく、改善効果を断定するものでもありません。</p>
        <ul className="mt-1 space-y-0.5 text-slate-400">
          <li>対象: {data.meta.universe}</li>
          <li>検証: ウォークフォワード {data.windows}窓 / 評価 {data.evaluated_races}レース / 払戻 {data.meta.payout_coverage}</li>
          <li>更新: {data.meta.generated_at}（UTC）/ 戦略エンジン v1（{data.strategies.length}戦略）</li>
          <li>制約: 1レース上限{formatYen(data.meta.constraints.race_budget)}・100円単位・見送り不可・追い上げ禁止・初期資金{formatYen(data.meta.constraints.bankroll0)}</li>
        </ul>
        {data.skipped.length > 0 && (
          <p className="mt-1 text-coral">⚠ 欠損: 払戻が取れず除外したレース {data.skipped.length}件（推測で補っていません）</p>
        )}
        <details className="mt-1">
          <summary className="cursor-pointer text-slate-400">前提と限界</summary>
          <ul className="mt-1 list-disc pl-4 text-slate-400">{data.meta.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
        </details>
      </section>

      <section className="rounded-xl border border-white/10 bg-surface p-3">
        <h3 className="text-[13px] font-bold text-slate-200">V1 と新戦略の比較</h3>
        <div className="scrollbar-none mt-2 flex gap-1.5 overflow-x-auto">
          {GROUPS.flatMap(([, f]) => data.strategies.filter((s) => f(s.name))).map((s) => (
            <button key={s.name} type="button" onClick={() => setSelected(s.name)}
              className={`shrink-0 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${selected === s.name ? "border-emerald bg-emerald/15 text-emerald" : "border-white/10 text-slate-400"}`}
              style={{ minHeight: 32 }}>{s.name}</button>
          ))}
        </div>
        <div className="mt-2"><Compare strategies={data.strategies} selected={sel.name} onSelect={setSelected} /></div>
      </section>

      {sel && <Detail strategy={sel} />}
      <Accuracy data={data} />
    </div>
  );
}
