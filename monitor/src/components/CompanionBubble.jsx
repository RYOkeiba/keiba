import { useState } from "react";
import CompanionAvatar from "./CompanionAvatar";
import { formatDateTime } from "../lib/format";

const STATUS_LABEL = {
  collecting: "偵察中",
  feature_building: "調教中",
  predicting: "追い切り中",
  ready: "待機(準備完了)",
  pdca_running: "研究中",
  result_hit: "的中報告",
  result_near_miss: "惜敗報告",
  idle: "待機中",
};

export default function CompanionBubble({ agentStatus }) {
  const [open, setOpen] = useState(false);
  if (!agentStatus) return null;

  return (
    <div className="relative px-4 pt-2">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-2.5 rounded-xl border border-white/10 bg-surface px-2.5 py-2 text-left shadow-card active:scale-[0.99]"
        style={{ minHeight: 48 }}
      >
        <CompanionAvatar status={agentStatus.status} className="h-10 w-10 shrink-0" />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="rounded bg-emerald/15 px-1.5 py-0.5 text-[10px] font-bold text-emerald">クロード</span>
            <span className="text-[10px] text-slate-500">{STATUS_LABEL[agentStatus.status] || agentStatus.status}</span>
          </div>
          <p className="truncate text-[12px] leading-snug text-slate-200">{agentStatus.message}</p>
        </div>
        <span className="shrink-0 text-[10px] text-slate-500">{open ? "閉じる ▲" : "詳細 ▼"}</span>
      </button>

      {open && (
        <div className="mt-1.5 rounded-xl border border-white/10 bg-surface-light p-3 text-[12px] shadow-card">
          <div className="flex items-center justify-between">
            <span className="text-slate-400">進捗</span>
            <span className="num font-bold text-slate-100">
              {agentStatus.progress_percent === null || agentStatus.progress_percent === undefined
                ? "---"
                : `${agentStatus.progress_percent}%`}
            </span>
          </div>
          <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-white/10">
            <div
              className="h-full rounded-full bg-gradient-to-r from-emerald to-gold"
              style={{ width: `${agentStatus.progress_percent ?? 0}%` }}
            />
          </div>
          <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
            <span>次の予定</span>
            <span className="num">
              {agentStatus.next_at
                ? agentStatus.next_at.startsWith("20")
                  ? formatDateTime(agentStatus.next_at)
                  : agentStatus.next_at
                : "未定"}
            </span>
          </div>
          {agentStatus.focus_race_id && (
            <div className="mt-1 flex items-center justify-between text-[11px] text-slate-500">
              <span>対象race_id</span>
              <span className="num">{agentStatus.focus_race_id}</span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
