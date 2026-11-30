/**
 * PDCA#5(試合エントリー・ファイトキャンプ・減量ピーキング調整)専用の定数。
 * PDCA#1〜#4のエンジン(`constants.ts` `pdca2Constants.ts`)は変更せず再利用のみに留めるため、
 * PDCA#5で新規に必要な定数はここに分離して定義する。
 */

/** 試合エントリーは何週間後まで可能か */
export const MIN_WEEKS_AHEAD = 2;
export const MAX_WEEKS_AHEAD = 6;

/** 計量時、階級上限をこの割合を超えて上回ったら失格(試合不成立) */
export const OVERWEIGHT_DQ_THRESHOLD_FRACTION = 0.02;

/** 階級上限超え(失格閾値未満)の場合に科す罰金の割合(基本賞金に対する比率) */
export const OVERWEIGHT_PENALTY_FINE_RATIO = 0.3;

/** 軽度オーバー(ペナルティ)時のランキングポイント減点 */
export const PENALTY_RANKING_PENALTY = -5;
/** 重度オーバー(失格)時のランキングポイント減点 */
export const DQ_RANKING_PENALTY = -15;

/** ピーキング予測: この値を超えるCNS疲労/関節ストレスを「疲労が高い」とみなす */
export const PEAKING_RISK_CNS_FATIGUE_THRESHOLD = 15;
export const PEAKING_RISK_JOINT_STRESS_THRESHOLD = 20;
/** 疲労が高い状態で、残り日数がこの値以下なら"risk"、それより多ければ"watch" */
export const PEAKING_WATCH_DAYS_REMAINING_THRESHOLD = 7;
