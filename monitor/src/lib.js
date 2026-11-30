// 表示ユーティリティ。数値は暗算せず、dashboard_data.json(Python側で計算)の値をそのまま整形するだけ。
export const fmtYen = (n, sign = false) =>
  n == null ? '—' : `${n < 0 ? '−' : sign && n > 0 ? '+' : ''}¥${Math.abs(n).toLocaleString('ja-JP')}`
export const fmtPct = (x) => (x == null ? '—' : `${(x * 100).toFixed(1)}%`)
export const fmtDate = (d) => (d ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : '—')
export const fmtTime = (iso) => (iso ? iso.slice(11, 16) : '—')
export const fmtMonthDayTime = (iso) => (iso ? `${fmtDate(iso.slice(0, 10))} ${fmtTime(iso)}` : '—')

// JRA枠番カラー(1白 2黒 3赤 4青 5黄 6緑 7橙 8桃)。bg/fg
export const FRAME = {
  1: ['#FFFFFF', '#111111'], 2: ['#111111', '#FFFFFF'], 3: ['#E11D2E', '#FFFFFF'], 4: ['#1E5BD8', '#FFFFFF'],
  5: ['#F5D90A', '#111111'], 6: ['#12A150', '#FFFFFF'], 7: ['#F97316', '#111111'], 8: ['#F472B6', '#111111'],
}
export const GRADE_STYLE = {
  G1: 'bg-gold-400 text-navy-900', G2: 'bg-rose-400 text-navy-900', G3: 'bg-emerald-400 text-navy-900',
}
export const ABILITY_W = { S: 100, A: 80, B: 60, C: 40, D: 20 }
export const ABILITY_COLOR = { S: '#F5C451', A: '#34D399', B: '#38BDF8', C: '#94A3B8', D: '#64748B' }
export const MARK_STYLE = { '◎': 'text-gold-400', '○': 'text-emerald-400', '▲': 'text-sky-300', '△': 'text-slate-300', '軸': 'text-gold-400' }
export const TAG_STYLE = {
  '期待値通り的中': 'bg-emerald-500/20 text-emerald-300 border-emerald-400/40',
  '的中あり(単勝・複勝)': 'bg-emerald-500/20 text-emerald-300 border-emerald-400/40',
  '過剰人気トラップ': 'bg-rose-500/20 text-rose-300 border-rose-400/40',
  '展開読み違い': 'bg-amber-500/20 text-amber-300 border-amber-400/40',
  'バイアス見落とし': 'bg-sky-500/20 text-sky-300 border-sky-400/40',
  '2着軸的中・3着ヒモ抜け': 'bg-gold-400/20 text-gold-300 border-gold-400/40',
  '分類不能': 'bg-slate-500/20 text-slate-300 border-slate-400/40',
}
export const DEPTH_STYLE = { 1: 'bg-slate-600 text-white', 2: 'bg-sky-500 text-navy-900', 3: 'bg-gold-400 text-navy-900' }

const JST = 9 * 60 * 60 * 1000
// 発走時刻(日本時間のnaive文字列)までの残り。nowは実時刻(JSTへ換算して比較)
export function countdown(postTime, now = new Date()) {
  if (!postTime) return { text: '—', past: false }
  const nowJst = new Date(now.getTime() + JST) // UTC表現のJST
  const [d, t] = postTime.split('T')
  const [y, m, dd] = d.split('-').map(Number)
  const [hh, mm] = t.split(':').map(Number)
  const target = Date.UTC(y, m - 1, dd, hh, mm)
  const diff = target - nowJst.getTime()
  if (diff <= 0) return { text: '発走済み', past: true }
  const days = Math.floor(diff / 86400000)
  const hours = Math.floor((diff % 86400000) / 3600000)
  const mins = Math.floor((diff % 3600000) / 60000)
  return { text: days > 0 ? `あと${days}日${hours}時間` : hours > 0 ? `あと${hours}時間${mins}分` : `あと${mins}分`, past: false }
}

export const hitLabel = (bet) => (bet.hit == null ? '未精算' : bet.hit ? 'HIT' : 'MISS')
