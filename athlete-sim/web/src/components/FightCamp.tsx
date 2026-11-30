import { useState } from "react";
import {
  OPPONENT_PRESETS,
  bookFightEntry,
  cancelFightEntry,
  daysUntilFight,
  loadSportMaster,
  predictPeakingStatus,
  projectWeightAtFightDay,
} from "../engine";
import type { CutAggressiveness, GameState } from "../engine";

const CUT_LABELS: Record<CutAggressiveness, string> = {
  none: "なし",
  moderate: "中程度",
  aggressive: "急激",
};

const PEAKING_LABELS: Record<"good" | "watch" | "risk", { label: string; className: string }> = {
  good: { label: "良好", className: "peaking--good" },
  watch: { label: "要注意", className: "peaking--watch" },
  risk: { label: "危険", className: "peaking--risk" },
};

interface FightCampProps {
  gameState: GameState;
  onUpdateState: (next: GameState) => void;
}

export function FightCamp({ gameState, onUpdateState }: FightCampProps) {
  const sportMaster = loadSportMaster();
  const weightClassSports = sportMaster.sports.filter((s) => s.hasWeightClass && (s.weightClasses?.length ?? 0) > 0);

  const entry = gameState.economy.upcomingFightEntry;

  if (entry) {
    const sport = sportMaster.sports.find((s) => s.id === entry.sportId)!;
    const weightClass = sport.weightClasses?.find((wc) => wc.id === entry.weightClassId);
    const daysRemaining = daysUntilFight(entry, gameState.athlete.day);
    const projectedWeight = projectWeightAtFightDay(entry, gameState.athlete.bodyWeightKg, gameState.athlete.day);
    const peaking = predictPeakingStatus(gameState.athlete, daysRemaining);
    const peakingInfo = PEAKING_LABELS[peaking];

    return (
      <div className="panel fight-camp">
        <h3 className="section-title">ファイトキャンプ進行中</h3>
        <div className="stat-row">
          <div className="stat-chip">
            <span className="stat-chip__label">残り日数</span>
            <span className="stat-chip__value">{Math.max(0, daysRemaining)}日</span>
          </div>
          <div className="stat-chip">
            <span className="stat-chip__label">ピーキング</span>
            <span className={`stat-chip__value ${peakingInfo.className}`}>{peakingInfo.label}</span>
          </div>
        </div>
        <p className="muted small">
          {sport.name} / {weightClass?.name}(上限{weightClass?.maxWeightKg}kg) / 対戦相手: {entry.opponentKey} /
          水抜き計画: {CUT_LABELS[entry.cutPlanned]}
        </p>
        <p className="muted small">
          現在の減量ペースを維持した場合の試合日時点の見込み体重(水抜き前): {projectedWeight.toFixed(1)}kg
          {weightClass && projectedWeight > weightClass.maxWeightKg && " ※このペースのままだと水抜きなしでは階級を作れません"}
        </p>
        <button
          type="button"
          className="link-btn"
          onClick={() => onUpdateState({ ...gameState, economy: cancelFightEntry(gameState.economy) })}
        >
          エントリーをキャンセル
        </button>
      </div>
    );
  }

  return <FightEntryForm gameState={gameState} onUpdateState={onUpdateState} weightClassSports={weightClassSports} />;
}

function FightEntryForm({
  gameState,
  onUpdateState,
  weightClassSports,
}: FightCampProps & { weightClassSports: ReturnType<typeof loadSportMaster>["sports"] }) {
  const [sportId, setSportId] = useState(weightClassSports[0]?.id ?? "");
  const sport = weightClassSports.find((s) => s.id === sportId) ?? weightClassSports[0];
  const [weightClassId, setWeightClassId] = useState(sport?.weightClasses?.[0]?.id ?? "");
  const [opponentKey, setOpponentKey] = useState<keyof typeof OPPONENT_PRESETS>("中堅");
  const [weeksAhead, setWeeksAhead] = useState(2);
  const [dietPaceKcalPerDay, setDietPaceKcalPerDay] = useState(-300);
  const [cutPlanned, setCutPlanned] = useState<CutAggressiveness>("moderate");
  const [reHydrationHours, setReHydrationHours] = useState(20);
  const [message, setMessage] = useState<string | null>(null);

  const currentSport = weightClassSports.find((s) => s.id === sportId) ?? weightClassSports[0];

  function handleSportChange(nextSportId: string) {
    setSportId(nextSportId);
    const nextSport = weightClassSports.find((s) => s.id === nextSportId);
    setWeightClassId(nextSport?.weightClasses?.[0]?.id ?? "");
  }

  function entry() {
    const { economy, result } = bookFightEntry(gameState.economy, gameState.athlete.day, {
      sportId,
      weightClassId,
      opponentKey,
      weeksAhead,
      cutPlanned,
      dietPaceKcalPerDay,
      reHydrationHours,
    });
    if (result.success) {
      onUpdateState({ ...gameState, economy });
      setMessage(null);
    } else {
      setMessage(result.reason ?? "エントリーできませんでした");
    }
  }

  if (!currentSport) {
    return <div className="panel">階級制競技のデータがありません。</div>;
  }

  return (
    <div className="panel fight-camp">
      <h3 className="section-title">試合にエントリーする</h3>
      {message && <p className="warn-text">{message}</p>}
      <label className="field">
        競技
        <select value={sportId} onChange={(e) => handleSportChange(e.target.value)}>
          {weightClassSports.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        階級
        <select value={weightClassId} onChange={(e) => setWeightClassId(e.target.value)}>
          {currentSport.weightClasses?.map((wc) => (
            <option key={wc.id} value={wc.id}>
              {wc.name}(上限{wc.maxWeightKg}kg)
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        対戦相手
        <select value={opponentKey} onChange={(e) => setOpponentKey(e.target.value as keyof typeof OPPONENT_PRESETS)}>
          {Object.keys(OPPONENT_PRESETS).map((key) => (
            <option key={key} value={key}>
              {key}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        試合まで: {weeksAhead}週間
        <input type="range" min={2} max={6} step={1} value={weeksAhead} onChange={(e) => setWeeksAhead(Number(e.target.value))} />
      </label>
      <label className="field">
        通常減量ペース: {dietPaceKcalPerDay}kcal/日(エントリー中は毎日自動適用)
        <input
          type="range"
          min={-1000}
          max={300}
          step={50}
          value={dietPaceKcalPerDay}
          onChange={(e) => setDietPaceKcalPerDay(Number(e.target.value))}
        />
      </label>
      <label className="field">
        前日水抜き量
        <div className="segmented">
          {(["none", "moderate", "aggressive"] as CutAggressiveness[]).map((c) => (
            <button
              key={c}
              type="button"
              className={cutPlanned === c ? "segmented__active" : ""}
              onClick={() => setCutPlanned(c)}
            >
              {CUT_LABELS[c]}
            </button>
          ))}
        </div>
      </label>
      <label className="field">
        計量〜試合までのリハイドレーション時間(h)
        <input
          type="number"
          min={0}
          max={48}
          value={reHydrationHours}
          onChange={(e) => setReHydrationHours(Number(e.target.value))}
        />
      </label>
      <button type="button" className="primary-btn" onClick={entry}>
        エントリーする
      </button>
    </div>
  );
}
