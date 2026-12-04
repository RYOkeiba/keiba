import { useEffect, useState } from "react";
import { panels } from "../components/RebuildViewKit";
import { fetchEvolutionHistory, normalizeEvolutionHistory } from "../lib/evolutionHistory.js";
import { formatPct, formatYen } from "../lib/format.js";

const statusLabels = { held: "保留", candidate: "研究候補", rejected: "不採用（研究内）" };
const reasonLabels = {
  no_registered_prestart_feature_snapshot: "発走前の特徴量証跡なし",
  fewer_than_101_unused_races: "未使用の評価対象が101件未満",
  mean_and_ci_below_market: "市場より低損失で、95%信頼区間の上限も0未満",
  market_or_uncertainty_gate_failed: "市場との比較または不確実性の基準を満たさず",
};
const streamLabels = { LOCAL: "地方", JRA: "中央" };
const loss = (n) => n == null ? "—" : (Object.is(n, -0) ? 0 : n).toFixed(4);

export function EvolutionHistoryPanel({ history }) {
  const { state, rows, rejected } = history;
  return <section className={panels} data-testid="evolution-history">
    <h2 className="font-bold">世代別の対数損失・仮想回収率</h2>
    <p className="mt-1 text-xs text-slate-400">シャドー研究専用。本番昇格はT-026で保留。仮想回収率100%超は長期目標で、完成・採否の条件ではありません。</p>
    {state === "unavailable" && <p className="mt-2 text-sm">世代評価データ未確認</p>}
    {state === "empty" && <p className="mt-2 text-sm">世代評価の記録なし</p>}
    {state === "invalid" && <p className="mt-2 text-sm">形式または証跡条件を満たす世代評価なし</p>}
    {rejected > 0 && <p className="mt-2 text-xs text-slate-400">条件外の記録 {rejected}件を除外</p>}
    {Object.entries(streamLabels).map(([stream, label]) => {
      const series = rows.filter((r) => r.stream_id === stream);
      return series.length > 0 && <div key={stream} className="mt-3 overflow-x-auto">
        <h3 className="mb-1 text-sm font-bold">{label}</h3>
        <table className="w-full text-left text-xs">
          <thead className="text-slate-400"><tr>
            {["世代 / 状態", "候補の損失", "市場の損失", "差 / 95%区間", "仮想回収率"].map((name) =>
              <th className="px-1 py-1 align-bottom" scope="col" key={name}>{name}</th>)}
          </tr></thead>
          <tbody>{series.map((g) => <tr key={g.key} className="border-t border-white/10 align-top">
            <th scope="row" className="px-1 py-1 font-normal">
              <strong>{g.generation}世代 {g.candidate_id}</strong><br />
              {statusLabels[g.status]} · {g.n_races}件<br />
              <span className="text-slate-400">{reasonLabels[g.reason]}<br />実行 {g.run_id} · {g.source_commit.slice(0, 8)}</span>
            </th>
            <td className="num px-1 py-1">{loss(g.candidate_log_loss)}</td>
            <td className="num px-1 py-1">{loss(g.market_log_loss)}</td>
            <td className="num px-1 py-1">{loss(g.mean_paired_difference)}<br />
              {g.confidence_interval_95 && <span className="text-slate-400">[{g.confidence_interval_95.map(loss).join(", ")}]</span>}
            </td>
            <td className="num px-1 py-1">{g.paper_roi_pct == null ? "—" : formatPct(g.paper_roi_pct)}<br />
              {g.paper_roi_pct != null && <span className="text-slate-400">{formatYen(g.paper_payout_yen)} / {formatYen(g.paper_stake_yen)}</span>}
            </td>
          </tr>)}</tbody>
        </table>
      </div>;
    })}
  </section>;
}

export default function EvolutionHistory() {
  const [history, setHistory] = useState(() => normalizeEvolutionHistory(null));
  useEffect(() => {
    const controller = new AbortController();
    fetchEvolutionHistory(controller.signal).then((result) => {
      if (!controller.signal.aborted) setHistory(result);
    });
    return () => controller.abort();
  }, []);
  return <EvolutionHistoryPanel history={history} />;
}
