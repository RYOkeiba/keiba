import STATUS from "./alpha-labels.json";
const STATES = {
  BATCH_COMPLETE: "次バッチ待ち",
  DATA_EXHAUSTED: "DATA_EXHAUSTED — 探索停止",
  REVIEW_REQUIRED: "審査待ち",
};
const FILTER = { all: "全条件", turf: "芝", dirt: "ダート", graded: "重賞" };
const RULE = { all: "全候補", top1: "上位1", top2: "上位2" };
const fmtDate = (s) => {
  if (!s || Number.isNaN(Date.parse(s))) return "未実行";
  return new Date(s).toLocaleString("ja-JP", { timeZone: "Asia/Tokyo", hour12: false });
};
const pct = (n) => typeof n === "number" && Number.isFinite(n) ? (n*100).toFixed(1)+"%" : "—";

export default function AlphaFactoryCard({ summary }) {
  const a = summary || {};
  const survivors = Array.isArray(a.survivors) ? a.survivors : [];
  const count = (n) => Number.isInteger(n) ? n : "—";
  return (
    <section aria-label="アルファ工場" data-testid="alpha-factory" className="space-y-3 rounded-xl border border-white/10 bg-surface p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-bold text-slate-100">アルファ工場</h2>
        <span className={a.data_exhausted ? "text-xs font-bold text-coral" : "text-xs text-slate-300"}>
          {STATUS[a.execution] || STATUS.UNAVAILABLE}
        </span>
      </div>
      {a.build_status && <p className="text-xs text-slate-300">直近の履歴構築ジョブ：{{
        success: "成功", in_progress: "構築中", queued: "待機中", failure: "異常停止",
        cancelled: "キャンセル", timed_out: "時間切れ", action_required: "対応待ち",
      }[a.build_status]}</p>}
      <p className="text-xs text-slate-400">{STATES[a.state] || "探索サマリー待ち"}{Number.isInteger(a.batch) ? " / バッチ "+a.batch+" / 3" : ""}</p>
      <div className="grid grid-cols-3 gap-2 text-center">
        {[
          ["探索仮説", a.n_hypotheses],
          ["棄却 KILLED", a.n_killed],
          ["生存 SURVIVOR", a.n_survivors],
        ].map(([label, value]) => (
          <div key={label} className="min-w-0 rounded-lg bg-surface-light p-2">
            <div className="text-[10px] leading-tight text-slate-400">{label}</div>
            <div className="num mt-1 text-xl font-bold text-slate-100">{count(value)}</div>
          </div>
        ))}
      </div>
      <p className="text-xs text-slate-400">連続生存ゼロ: {count(a.zero_streak)} / 3</p>
      <p className="text-xs text-slate-400">最終実行 (JST): {fmtDate(a.last_run_at)}</p>
      {a.last_conclusion === "success" && <p className="text-xs text-slate-300">最新の探索実行は成功</p>}
      {a.last_conclusion && a.last_conclusion !== "success" && (
        <p className="text-xs text-coral">最新の探索は停止 — {a.last_conclusion}（表示データは以前の成功分の場合があります）</p>
      )}
      {a.summary_run_at && <p className="text-[11px] text-slate-500">サマリー取得元: {fmtDate(a.summary_run_at)} JST</p>}
      <div className="space-y-2">
        <h3 className="text-xs font-bold text-slate-300">SURVIVOR 一覧</h3>
        {!survivors.length ? (
          <p className="text-xs text-slate-400">{a.n_survivors === 0 ? "生存候補なし" : "データなし"}</p>
        ) : survivors.map((s, i) => (
          <div key={i} className="rounded-lg border border-white/10 p-2 text-xs text-slate-300" data-testid="alpha-survivor">
            <p className="font-bold">{FILTER[s.filter] || "不明"} / 残差 {typeof s.threshold === "number" ? s.threshold.toFixed(3) : "—"} / {RULE[s.rule] || "不明"}</p>
            <p className="mt-1 break-words">件数 {count(s.n)} · ROI {pct(s.roi)} · 上位1%除外 {pct(s.trimmed_roi)} · 95%CI下限 {pct(s.ci95_lower)}</p>
          </div>
        ))}
      </div>
      <p className="text-[11px] leading-relaxed text-slate-500">仮想研究のみ。確定オッズによる過去データ検証であり、本番採用・将来の利益を示しません。</p>
    </section>
  );
}
