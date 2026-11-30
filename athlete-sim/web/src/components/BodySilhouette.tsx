interface BodySilhouetteProps {
  hypertrophy: number;
  maxStrength: number;
}

function clamp01(x: number): number {
  return Math.min(1, Math.max(0, x));
}

/**
 * 筋肥大(hypertrophy)・最大筋力(maxStrength)フィットネス値から、簡易的な体型イメージを描く。
 * 実際の筋肉部位ごとのシミュレーションはしていない(エンジンは6軸の集約値のみ保持する設計)ため、
 * あくまで「成長の手触り」を視覚化するイラスト表現であることを明示する。
 */
export function BodySilhouette({ hypertrophy, maxStrength }: BodySilhouetteProps) {
  // 早い段階でも見た目の変化が分かりやすいようsqrtで非線形化する(0-100想定のゲージと同じスケール)
  const hFrac = Math.sqrt(clamp01(hypertrophy / 100));
  const sFrac = Math.sqrt(clamp01(maxStrength / 100));

  const muscleFill = `rgba(79, 140, 255, ${0.25 + 0.55 * hFrac})`;
  const muscleStroke = `rgba(79, 140, 255, ${0.5 + 0.4 * hFrac})`;
  const base = "#2a2e38";

  const shoulderRx = 34 + 12 * sFrac;
  const chestRx = 24 + 13 * hFrac;
  const chestRy = 22 + 6 * hFrac;
  const armRx = 9 + 7 * hFrac;
  const quadRx = 15 + 7 * hFrac;
  const absWidth = 20 + 8 * hFrac;

  return (
    <div className="body-silhouette">
      <svg viewBox="0 0 200 320" width="140" height="224" role="img" aria-label="体型イメージ(筋肥大・最大筋力から簡易表示)">
        {/* 頭・首 */}
        <circle cx="100" cy="28" r="17" fill={base} />
        <rect x="92" y="43" width="16" height="12" fill={base} />
        {/* 肩 */}
        <ellipse cx="100" cy="65" rx={shoulderRx} ry="15" fill={base} />
        {/* 上腕(左右) */}
        <ellipse cx={100 - shoulderRx + 6} cy="95" rx={armRx} ry="26" fill={muscleFill} stroke={muscleStroke} />
        <ellipse cx={100 + shoulderRx - 6} cy="95" rx={armRx} ry="26" fill={muscleFill} stroke={muscleStroke} />
        {/* 前腕(左右) */}
        <ellipse cx={100 - shoulderRx + 4} cy="140" rx={armRx - 2} ry="20" fill={base} />
        <ellipse cx={100 + shoulderRx - 4} cy="140" rx={armRx - 2} ry="20" fill={base} />
        {/* 胸(大胸筋) */}
        <ellipse cx="100" cy="90" rx={chestRx} ry={chestRy} fill={muscleFill} stroke={muscleStroke} />
        {/* 腹(腹直筋、簡易セグメント) */}
        {[0, 1, 2].map((row) => (
          <g key={row}>
            <rect
              x={100 - absWidth / 2}
              y={118 + row * 16}
              width={absWidth / 2 - 2}
              height="13"
              rx="2"
              fill={muscleFill}
              stroke={muscleStroke}
            />
            <rect
              x={100 + 2}
              y={118 + row * 16}
              width={absWidth / 2 - 2}
              height="13"
              rx="2"
              fill={muscleFill}
              stroke={muscleStroke}
            />
          </g>
        ))}
        {/* 骨盤〜腰 */}
        <rect x="80" y="168" width="40" height="18" rx="6" fill={base} />
        {/* 大腿(左右) */}
        <ellipse cx="88" cy="225" rx={quadRx} ry="38" fill={muscleFill} stroke={muscleStroke} />
        <ellipse cx="112" cy="225" rx={quadRx} ry="38" fill={muscleFill} stroke={muscleStroke} />
        {/* 下腿(左右) */}
        <ellipse cx="88" cy="285" rx={quadRx - 5} ry="26" fill={base} />
        <ellipse cx="112" cy="285" rx={quadRx - 5} ry="26" fill={base} />
      </svg>
      <p className="muted small body-silhouette__caption">
        体型イメージ(筋肥大・最大筋力から簡易表示。部位別シミュレーションではありません)
      </p>
    </div>
  );
}
