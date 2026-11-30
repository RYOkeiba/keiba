// 相棒クロード: 知的テック軍師風のSVGアバター(表情差分: neutral / happy / think / alert)
const MOUTH = {
  neutral: <path d="M42 66 Q50 69 58 66" stroke="#0A1020" strokeWidth="2" fill="none" strokeLinecap="round" />,
  happy: <path d="M40 64 Q50 74 60 64" stroke="#0A1020" strokeWidth="2.2" fill="none" strokeLinecap="round" />,
  think: <path d="M43 67 L57 65" stroke="#0A1020" strokeWidth="2" fill="none" strokeLinecap="round" />,
  alert: <ellipse cx="50" cy="67" rx="4" ry="4.5" fill="#0A1020" />,
}
const BROWS = {
  neutral: ['M33 41 L45 40', 'M55 40 L67 41'],
  happy: ['M33 40 Q39 36 45 39', 'M55 39 Q61 36 67 40'],
  think: ['M33 38 L45 41', 'M55 38 L67 38'],
  alert: ['M33 36 L45 40', 'M55 40 L67 36'],
}

export default function Companion({ expression = 'neutral', size = 52 }) {
  const ex = MOUTH[expression] ? expression : 'neutral'
  return (
    <svg width={size} height={size} viewBox="0 0 100 100" role="img" aria-label={`相棒クロード(${ex})`} data-testid="companion-avatar" data-expression={ex}>
      <circle cx="50" cy="50" r="48" fill="#111A2E" stroke="#10B981" strokeWidth="2" />
      <path d="M22 52 Q20 18 50 16 Q80 18 78 52 Q70 30 50 30 Q30 30 22 52Z" fill="#26355A" />
      <rect x="28" y="28" width="44" height="46" rx="18" fill="#F1D9C4" />
      <path d="M28 44 Q50 26 72 44 L72 36 Q50 18 28 36Z" fill="#26355A" />
      <rect x="22" y="44" width="8" height="14" rx="3" fill="#10B981" />
      <rect x="70" y="44" width="8" height="14" rx="3" fill="#10B981" />
      <path d="M26 58 Q24 76 40 80" stroke="#10B981" strokeWidth="2" fill="none" />
      {BROWS[ex].map((d, i) => <path key={i} d={d} stroke="#26355A" strokeWidth="2.4" strokeLinecap="round" fill="none" />)}
      <g className="blink">
        <rect x="31" y="46" width="16" height="11" rx="4" fill="#0A1020" stroke="#34D399" strokeWidth="1.8" />
        <rect x="53" y="46" width="16" height="11" rx="4" fill="#0A1020" stroke="#34D399" strokeWidth="1.8" />
        <circle cx="39" cy="51.5" r="2.6" fill="#34D399" />
        <circle cx="61" cy="51.5" r="2.6" fill="#34D399" />
      </g>
      <path d="M47 51 L53 51" stroke="#34D399" strokeWidth="1.8" />
      {MOUTH[ex]}
      <path d="M30 80 Q50 92 70 80 L74 96 L26 96Z" fill="#10B981" />
      <path d="M46 84 L50 92 L54 84" fill="#F5C451" />
    </svg>
  )
}
