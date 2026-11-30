/**
 * PDCA#2(試合シミュレーター・経済ループ)専用の定数。
 * PDCA#1のエンジン(`constants.ts`で定義される値)は変更せず再利用のみに留めるため、
 * PDCA#2で新規に必要な定数はここに分離して定義する。
 */

/** CNS疲労が試合当日のレーティングに与える減衰の強さ */
export const MATCH_FATIGUE_PENALTY_COEF = 0.004;

/** 敗者にも入る、慰労賞金/ランキングポイントの比率(0-1) */
export const LOSER_PRIZE_MONEY_RATIO = 0.2;
export const LOSER_RANKING_POINTS_RATIO = 0.1;
