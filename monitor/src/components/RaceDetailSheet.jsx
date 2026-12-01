import { useState } from "react";
import { GradeBadge, MarkBadge, RankBadge, HitStamp } from "./Badges";
import TimelineStepper from "./TimelineStepper";
import { formatDateTime, formatYen } from "../lib/format";

const VIEWS = [
  { key: "entries", label: "出馬表＆能力ゲージ" },
  { key: "bets", label: "買い目＆結果" },
  { key: "info", label: "収集情報＆メモ" },
];

export default function RaceDetailSheet({ race, onClose }) {
  const [view, setView] = useState("entries");
  if (!race) return null;

  return (
    <div className="fixed inset-0 z-40 flex items-end justify-center bg-black/60" onClick={onClose}>
      <div
        className="safe-bottom max-h-[86vh] w-full max-w-md overflow-y-auto rounded-t-2xl border-t border-white/10 bg-surface"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 bg-surface px-4 pt-3 pb-2">
          <div className="mx-auto mb-2 h-1 w-10 rounded-full bg-white/15" />
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1.5">
              <GradeBadge grade={race.grade} />
              <h2 className="truncate text-[16px] font-bold text-slate-50">{race.race_name}</h2>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="flex h-8 w-8 items-center justify-center rounded-full bg-surface-light text-slate-300"
              aria-label="閉じる"
            >
              ✕
            </button>
          </div>
          <p className="num mt-1 text-[11px] text-slate-500">
            {race.basho || "開催地不明"}{race.race_number ? `${race.race_number}R` : ""} ・ {formatDateTime(race.post_time)}発走 ・ race_id {race.race_id ?? "不明"}
          </p>

          <div className="scrollbar-none mt-2 flex gap-1.5 overflow-x-auto">
            {VIEWS.map((v) => (
              <button
                key={v.key}
                type="button"
                onClick={() => setView(v.key)}
                className={`shrink-0 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${
                  view === v.key ? "border-emerald bg-emerald/15 text-emerald" : "border-white/10 text-slate-400"
                }`}
                style={{ minHeight: 32 }}
              >
                {v.label}
              </button>
            ))}
          </div>
        </div>

        <div className="px-4 pb-6 pt-1">
          {view === "entries" && <EntriesView race={race} />}
          {view === "bets" && <BetsView race={race} />}
          {view === "info" && <InfoView race={race} />}
        </div>
      </div>
    </div>
  );
}

function EntriesView({ race }) {
  const entries = race.entries || [];
  if (entries.length === 0) {
    return <p className="py-6 text-center text-[12px] text-slate-500">出走馬データ未取得(予定/未確定)</p>;
  }
  const marked = entries.filter((e) => e.mark);
  return (
    <div className="space-y-2 pt-3">
      {marked.length === 0 && (
        <p className="rounded-lg border border-white/10 bg-surface-light px-2.5 py-2 text-[11px] text-slate-500">
          印未確定(予想データ未取得)。無い印は表示しません。
        </p>
      )}
      {entries.map((e) => (
        <div key={`${e.race_id}-${e.umaban}`} className="rounded-lg border border-white/10 bg-surface-light p-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="num flex h-7 w-7 items-center justify-center rounded-md border border-white/10 bg-surface text-[13px] font-bold">
                {e.umaban ?? "-"}
              </span>
              <span className="text-[13px] font-semibold text-slate-100">{e.horse_name || "馬名未取得"}</span>
              <MarkBadge mark={e.mark} />
              {!!e.is_second_fix && (
                <span className="rounded border border-sky-400/50 bg-sky-400/10 px-1.5 py-0.5 text-[10px] font-bold text-sky-300">
                  2着固定軸
                </span>
              )}
            </div>
            <RankBadge rank={e.rank_label} />
          </div>
          <div className="num mt-1.5 grid grid-cols-3 gap-2 text-[11px] text-slate-400">
            <Gauge label="1着突破力" value={e.model_prob} />
            <Stat label="人気" value={e.popularity ? `${e.popularity}人気` : "---"} />
            <Stat label="オッズ" value={e.odds ?? "---"} />
          </div>
          {e.theory && (e.theory.tag || e.theory.evidence || e.theory.falsification) && (
            <div className="mt-2 rounded-md border border-gold/20 bg-gold/5 p-2 text-[11px]">
              {e.theory.tag && <p className="font-semibold text-gold">{e.theory.tag}</p>}
              {e.theory.evidence && <p className="mt-0.5 text-slate-300">根拠: {e.theory.evidence}</p>}
              {e.theory.falsification && <p className="mt-0.5 text-slate-500">反証条件: {e.theory.falsification}</p>}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function Gauge({ label, value }) {
  const pct = value === null || value === undefined ? null : Math.round(value * 100);
  return (
    <div>
      <div className="flex items-center justify-between">
        <span className="text-slate-500">{label}</span>
        <span className="num font-bold text-slate-200">{pct === null ? "---" : `${pct}%`}</span>
      </div>
      <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-white/10">
        <div className="h-full rounded-full bg-gradient-to-r from-emerald to-gold" style={{ width: `${pct ?? 0}%` }} />
      </div>
    </div>
  );
}

function Stat({ label, value }) {
  return (
    <div>
      <div className="text-slate-500">{label}</div>
      <div className="num font-bold text-slate-200">{value}</div>
    </div>
  );
}

function BetsView({ race }) {
  const bets = race.bets_and_results || [];
  if (bets.length === 0) {
    return <p className="py-6 text-center text-[12px] text-slate-500">買い目・結果データなし(未精算/見送り)</p>;
  }
  return (
    <div className="space-y-2 pt-3">
      {bets.map((b) => (
        <div key={b.id} className="rounded-lg border border-white/10 bg-surface-light p-3">
          <div className="flex items-center justify-between">
            <span className="text-[12px] font-bold text-slate-200">
              {b.source === "favorite_baseline" ? "ベースライン(1番人気単勝)"
                : b.source === "owner_provided" ? "参考(部門記録・実際の賭けではない)"
                : "AI買い目"}
            </span>
            <HitStamp hit={b.hit} />
          </div>
          {b.picks_summary && (
            <p className="mt-1 whitespace-pre-line text-[11px] text-slate-400">{b.picks_summary}</p>
          )}
          <div className="num mt-2 grid grid-cols-3 gap-2 text-[11px]">
            <Stat label="投資" value={formatYen(b.stake)} />
            <Stat label="払戻" value={formatYen(b.payout)} />
            <Stat label="損益" value={formatYen((b.payout ?? 0) - (b.stake ?? 0))} />
          </div>
          {(b.finish_1 || b.finish_2 || b.finish_3) && (
            <p className="num mt-2 text-[11px] text-slate-400">
              確定: 1着{b.finish_1 || "---"} / 2着{b.finish_2 || "---"} / 3着{b.finish_3 || "---"}
              {b.finish_4 && ` / 4着${b.finish_4}`}
              {b.finish_5 && ` / 5着${b.finish_5}`}
            </p>
          )}
        </div>
      ))}
    </div>
  );
}

function InfoView({ race }) {
  const notes = race.notes || [];
  return (
    <div className="space-y-3 pt-3">
      <div className="rounded-lg border border-white/10 bg-surface-light p-3">
        <h4 className="text-[12px] font-bold text-slate-200">タイムライン</h4>
        <div className="mt-2">
          <TimelineStepper steps={race.timeline || []} />
        </div>
      </div>
      <div className="rounded-lg border border-white/10 bg-surface-light p-3">
        <h4 className="text-[12px] font-bold text-slate-200">race_notes(収集情報・答え合わせメモ)</h4>
        {notes.length === 0 ? (
          <p className="mt-2 text-[11px] text-slate-500">メモなし</p>
        ) : (
          <ul className="mt-2 space-y-1.5 text-[11px] text-slate-400">
            {notes.map((n) => (
              <li key={n.id}>・{n.note_text}</li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
