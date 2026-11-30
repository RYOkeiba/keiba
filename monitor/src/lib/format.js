export function formatYen(n) {
  if (n === null || n === undefined) return "---";
  const sign = n < 0 ? "-" : "";
  return `${sign}¥${Math.abs(n).toLocaleString("ja-JP")}`;
}

export function formatPct(n, digits = 1) {
  if (n === null || n === undefined) return "---";
  return `${n.toFixed(digits)}%`;
}

export function formatDateTime(iso) {
  if (!iso) return "未定";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const mm = d.getMonth() + 1;
  const dd = d.getDate();
  const hh = String(d.getHours()).padStart(2, "0");
  const mi = String(d.getMinutes()).padStart(2, "0");
  return `${mm}/${dd} ${hh}:${mi}`;
}

export function formatCountdown(seconds) {
  if (seconds === null || seconds === undefined) return "---";
  if (seconds <= 0) return "発走済み";
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const mins = Math.floor((seconds % 3600) / 60);
  if (days > 0) return `${days}日${hours}時間後`;
  if (hours > 0) return `${hours}時間${mins}分後`;
  return `${mins}分後`;
}

export const WAKU_COLORS = {
  1: { bg: "#FFFFFF", fg: "#0B1120", ring: "#CBD5E1" },
  2: { bg: "#111827", fg: "#FFFFFF", ring: "#475569" },
  3: { bg: "#DC2626", fg: "#FFFFFF", ring: "#DC2626" },
  4: { bg: "#2563EB", fg: "#FFFFFF", ring: "#2563EB" },
  5: { bg: "#EAB308", fg: "#0B1120", ring: "#EAB308" },
  6: { bg: "#16A34A", fg: "#FFFFFF", ring: "#16A34A" },
  7: { bg: "#F97316", fg: "#0B1120", ring: "#F97316" },
  8: { bg: "#EC4899", fg: "#FFFFFF", ring: "#EC4899" },
};

export const GRADE_COLORS = {
  G1: "text-gold border-gold/60 bg-gold/10",
  G2: "text-sky-300 border-sky-400/50 bg-sky-400/10",
  G3: "text-emerald border-emerald/50 bg-emerald/10",
};

export const RANK_COLORS = {
  S: "text-gold",
  A: "text-emerald",
  B: "text-sky-300",
  C: "text-slate-300",
  D: "text-slate-500",
};

export function judgmentBadgeClass(judgment) {
  switch (judgment) {
    case "採用":
      return "text-emerald border-emerald/50 bg-emerald/10";
    case "不採用":
      return "text-coral border-coral/50 bg-coral/10";
    case "定義修正":
      return "text-sky-300 border-sky-400/50 bg-sky-400/10";
    case "事前登録(検証中)":
      return "text-gold border-gold/50 bg-gold/10";
    default:
      return "text-slate-400 border-slate-500/40 bg-slate-500/10";
  }
}
