import { BodySilhouette } from "./BodySilhouette";
import { Gauge } from "./Gauge";
import type { GameState } from "../engine";

const FITNESS_LABELS: Record<string, string> = {
  maxStrength: "最大筋力",
  power: "爆発的パワー",
  hypertrophy: "筋肥大",
  vo2max: "VO2max",
  anaerobicCapacity: "無酸素耐性",
  skill: "競技技術",
};

const FATIGUE_LABELS: Record<string, string> = {
  cnsFatigue: "CNS疲労",
  muscleDamage: "筋損傷",
  jointStress: "関節/腱ストレス",
};

const FITNESS_GAUGE_MAX = 100;
const FATIGUE_GAUGE_MAX = 60;

interface DashboardProps {
  gameState: GameState;
}

export function Dashboard({ gameState }: DashboardProps) {
  const { athlete, economy } = gameState;
  const recentInjuries = athlete.injuryEvents.slice(-5).reverse();
  const rankingEntries = Object.entries(economy.rankingPointsBySport);

  return (
    <div className="panel">
      <div className="stat-row">
        <div className="stat-chip">
          <span className="stat-chip__label">Day</span>
          <span className="stat-chip__value">{athlete.day}</span>
        </div>
        <div className="stat-chip">
          <span className="stat-chip__label">所持金</span>
          <span className="stat-chip__value">¥{economy.moneyYen.toLocaleString()}</span>
        </div>
        <div className="stat-chip">
          <span className="stat-chip__label">体重</span>
          <span className="stat-chip__value">{athlete.bodyWeightKg.toFixed(1)}kg</span>
        </div>
      </div>

      <BodySilhouette hypertrophy={athlete.fitness.hypertrophy} maxStrength={athlete.fitness.maxStrength} />

      <Gauge
        label="グリコーゲン"
        value={athlete.glycogen}
        max={100}
        tone="neutral"
        valueLabel={`${athlete.glycogen.toFixed(0)}%`}
      />

      <h3 className="section-title">フィットネス</h3>
      {Object.entries(athlete.fitness).map(([axis, value]) => (
        <Gauge
          key={axis}
          label={FITNESS_LABELS[axis] ?? axis}
          value={value}
          max={FITNESS_GAUGE_MAX}
          tone="fitness"
        />
      ))}

      <h3 className="section-title">疲労</h3>
      {Object.entries(athlete.fatigue).map(([axis, value]) => (
        <Gauge
          key={axis}
          label={FATIGUE_LABELS[axis] ?? axis}
          value={value}
          max={FATIGUE_GAUGE_MAX}
          tone="fatigue"
        />
      ))}

      {rankingEntries.length > 0 && (
        <>
          <h3 className="section-title">ランキングポイント</h3>
          <ul className="plain-list">
            {rankingEntries.map(([sportId, points]) => (
              <li key={sportId}>
                {sportId}: {points}pt
              </li>
            ))}
          </ul>
        </>
      )}

      <h3 className="section-title">怪我履歴(直近5件)</h3>
      {recentInjuries.length === 0 ? (
        <p className="muted">怪我はありません。</p>
      ) : (
        <ul className="plain-list">
          {recentInjuries.map((injury, i) => (
            <li key={i}>
              Day{injury.day}: {injury.exerciseId} (リスク{injury.riskScore.toFixed(2)}) — {injury.cause}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
