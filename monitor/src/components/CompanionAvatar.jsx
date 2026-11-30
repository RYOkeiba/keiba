const EXPRESSIONS = {
  result_hit: "happy",
  ready: "happy",
  collecting: "focus",
  predicting: "focus",
  pdca_running: "focus",
  result_near_miss: "concern",
  idle: "neutral",
};

export default function CompanionAvatar({ status, className }) {
  const expr = EXPRESSIONS[status] || "neutral";
  return (
    <svg viewBox="0 0 64 64" className={className} role="img" aria-label="相棒AI クロード">
      <defs>
        <linearGradient id="cl-visor" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#10B981" />
          <stop offset="100%" stopColor="#0EA5E9" />
        </linearGradient>
      </defs>
      <circle cx="32" cy="32" r="30" fill="#111827" stroke="#F59E0B" strokeWidth="2" />
      <circle cx="32" cy="32" r="30" fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="1" />
      {/* 頭部シルエット */}
      <rect x="14" y="16" width="36" height="28" rx="12" fill="#1E293B" />
      {/* バイザー */}
      <rect x="18" y="24" width="28" height="12" rx="6" fill="url(#cl-visor)" opacity="0.9" />
      {expr === "happy" && (
        <>
          <path d="M23 29 q3 4 6 0" stroke="#0B1120" strokeWidth="2" fill="none" strokeLinecap="round" />
          <path d="M35 29 q3 4 6 0" stroke="#0B1120" strokeWidth="2" fill="none" strokeLinecap="round" />
        </>
      )}
      {expr === "focus" && (
        <>
          <rect x="22" y="28" width="6" height="2.4" fill="#0B1120" rx="1" />
          <rect x="36" y="28" width="6" height="2.4" fill="#0B1120" rx="1" />
        </>
      )}
      {expr === "concern" && (
        <>
          <path d="M23 30 q3 -3 6 0" stroke="#0B1120" strokeWidth="2" fill="none" strokeLinecap="round" />
          <path d="M35 30 q3 -3 6 0" stroke="#0B1120" strokeWidth="2" fill="none" strokeLinecap="round" />
        </>
      )}
      {expr === "neutral" && (
        <>
          <circle cx="25" cy="30" r="1.6" fill="#0B1120" />
          <circle cx="39" cy="30" r="1.6" fill="#0B1120" />
        </>
      )}
      {/* アンテナ */}
      <line x1="32" y1="16" x2="32" y2="9" stroke="#F59E0B" strokeWidth="2" strokeLinecap="round" />
      <circle cx="32" cy="7" r="2.4" fill="#F59E0B" />
      {/* 口 */}
      <rect x="27" y="39" width="10" height="2" rx="1" fill="#475569" />
    </svg>
  );
}
