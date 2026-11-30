import { useState } from "react";
import {
  consumeSupplement,
  currentGymRank,
  loadExerciseMaster,
  loadJobMaster,
  loadSupplementMaster,
  stepGameDayWithFightCamp,
} from "../engine";
import type { GameState, IntensityMode, SessionItem } from "../engine";
import {
  deleteWeekPlanTemplate,
  loadWeekPlanTemplates,
  saveWeekPlanTemplate,
  type SerializableDayPlan,
  type WeekPlanTemplate,
} from "../weekPlanTemplates";

const MAX_REPEAT_WEEKS = 12;

const MODE_LABELS: Record<IntensityMode, string> = {
  conservative: "堅実",
  standard: "標準",
  overreach: "限界突破",
};

interface Slot {
  id: number;
  exerciseId: string;
  mode: IntensityMode;
  amount: number;
}

type DayKind = "rest" | "train" | "job";

interface DayPlan {
  kind: DayKind;
  slots: Slot[];
  jobId: string;
}

const DAY_LABELS = ["月", "火", "水", "木", "金", "土", "日"];

let nextSlotId = 1;

function isTimeBasedExercise(exerciseType: string): boolean {
  return exerciseType === "aerobic" || exerciseType === "skill";
}

function makeEmptyDayPlan(defaultJobId: string): DayPlan {
  return { kind: "rest", slots: [], jobId: defaultJobId };
}

function makeSlot(exerciseId: string, exerciseType: string): Slot {
  return {
    id: nextSlotId++,
    exerciseId,
    mode: "standard",
    amount: isTimeBasedExercise(exerciseType) ? 20 : 3,
  };
}

interface WeekPlannerProps {
  gameState: GameState;
  onApplyWeek: (nextState: GameState, log: string[]) => void;
}

export function WeekPlanner({ gameState, onApplyWeek }: WeekPlannerProps) {
  const exerciseMaster = loadExerciseMaster();
  const jobMaster = loadJobMaster();
  const supplementMaster = loadSupplementMaster();
  const gymRank = currentGymRank(gameState.economy);
  const defaultExercise = exerciseMaster.exercises.find((e) => e.gymRankRequired <= gymRank) ?? exerciseMaster.exercises[0];
  const defaultJobId = jobMaster.jobs[0].id;

  const [sleepQuality, setSleepQuality] = useState(0.7);
  const [carbIntakeGrams, setCarbIntakeGrams] = useState(280);
  const [selectedSupplementIds, setSelectedSupplementIds] = useState<string[]>([]);
  const [days, setDays] = useState<DayPlan[]>(() =>
    Array.from({ length: 7 }, () => makeEmptyDayPlan(defaultJobId)),
  );
  const [repeatWeeks, setRepeatWeeks] = useState(1);
  const [templates, setTemplates] = useState<WeekPlanTemplate[]>(() => loadWeekPlanTemplates());
  const [templateName, setTemplateName] = useState("");
  const [selectedTemplateName, setSelectedTemplateName] = useState("");
  const [templateMessage, setTemplateMessage] = useState<string | null>(null);

  function updateDay(index: number, patch: Partial<DayPlan>) {
    setDays((prev) => prev.map((d, i) => (i === index ? { ...d, ...patch } : d)));
  }

  function addSlot(index: number) {
    setDays((prev) =>
      prev.map((d, i) => (i === index ? { ...d, slots: [...d.slots, makeSlot(defaultExercise.id, defaultExercise.type)] } : d)),
    );
  }

  function updateSlot(dayIndex: number, slotId: number, patch: Partial<Slot>) {
    setDays((prev) =>
      prev.map((d, i) =>
        i === dayIndex ? { ...d, slots: d.slots.map((s) => (s.id === slotId ? { ...s, ...patch } : s)) } : d,
      ),
    );
  }

  function removeSlot(dayIndex: number, slotId: number) {
    setDays((prev) =>
      prev.map((d, i) => (i === dayIndex ? { ...d, slots: d.slots.filter((s) => s.id !== slotId) } : d)),
    );
  }

  function toggleSupplement(id: string) {
    setSelectedSupplementIds((prev) => (prev.includes(id) ? prev.filter((s) => s !== id) : [...prev, id]));
  }

  /** 月曜(先頭)の内容を他の曜日すべてにコピーする(7日分を1つずつ設定する手間を省く) */
  function copyMondayToAllDays() {
    const source = days[0];
    setDays((prev) =>
      prev.map((d, i) =>
        i === 0
          ? d
          : {
              kind: source.kind,
              jobId: source.jobId,
              slots: source.slots.map((s) => ({ ...s, id: nextSlotId++ })),
            },
      ),
    );
  }

  function applyWeek() {
    let state = gameState;
    const log: string[] = [];

    for (let week = 0; week < repeatWeeks; week++) {
    for (let i = 0; i < days.length; i++) {
      const day = days[i];
      // day.kindが"train"でない間はUI上スロット編集を隠しているだけで、
      // day.slots自体は保持している(トレーニングに戻した時に設定が残っていた方が親切なため)。
      // そのため、セッションへの変換はkindが"train"の時だけ行う(そうしないと、休養/バイトに
      // 切り替えた後も見えないところでトレーニングが実行されてしまう)。
      const sessions: SessionItem[] =
        day.kind === "train"
          ? day.slots.map((slot) => {
              const exercise = exerciseMaster.exercises.find((e) => e.id === slot.exerciseId)!;
              const timeBased = isTimeBasedExercise(exercise.type);
              return {
                exerciseId: slot.exerciseId,
                mode: slot.mode,
                sets: timeBased ? undefined : slot.amount,
                minutes: timeBased ? slot.amount : undefined,
              };
            })
          : [];

      // 在庫がある分だけサプリを使用し、使った分は在庫から消費する
      let economy = state.economy;
      const usableSupplementIds = selectedSupplementIds.filter((id) => (economy.supplementInventory[id] ?? 0) > 0);
      for (const id of usableSupplementIds) {
        economy = consumeSupplement(economy, id);
      }
      state = { ...state, economy };

      const result = stepGameDayWithFightCamp(state, {
        sessions,
        sleepQuality,
        carbIntakeGrams,
        supplementIds: usableSupplementIds,
        jobId: day.kind === "job" ? day.jobId : undefined,
      });
      state = result.state;

      const dayLabel = `${DAY_LABELS[i]}(Day${result.summary.day})`;
      const parts: string[] = [`${dayLabel}: Form=${result.summary.form.toFixed(1)}`];
      if (day.kind === "job" && result.jobOutcome) {
        parts.push(`バイト+¥${result.jobOutcome.payYen.toLocaleString()}`);
      }
      if (result.blockedSessions.length > 0) {
        parts.push(
          `実行不可(設備不足): ${result.blockedSessions.map((s) => s.exerciseId).join(", ")}`,
        );
      }
      if (result.summary.injuryTriggeredToday) {
        parts.push("⚠怪我が発生しました");
      }
      if (result.fightResolution) {
        const r = result.fightResolution;
        if (r.disqualified) {
          parts.push(`🥊試合日: 計量失格(${r.weighInWeightKg.toFixed(1)}kg/上限${r.weightLimitKg}kg)、試合は行われませんでした`);
        } else {
          const penaltyText = r.penaltyYen > 0 ? `、計量オーバーで罰金¥${r.penaltyYen.toLocaleString()}` : "";
          parts.push(
            `🥊試合日: 計量${r.passedWeighIn ? "パス" : "オーバー"}(${r.weighInWeightKg.toFixed(1)}kg/上限${r.weightLimitKg}kg)、` +
              `${r.matchOutcome?.won ? "勝利" : "敗北"}${penaltyText}`,
          );
        }
      }
      log.push(parts.join(" / "));
    }
    }

    onApplyWeek(state, log);
    setDays(Array.from({ length: 7 }, () => makeEmptyDayPlan(defaultJobId)));
    setRepeatWeeks(1);
  }

  function handleSaveTemplate() {
    const trimmedName = templateName.trim();
    if (!trimmedName) {
      setTemplateMessage("テンプレート名を入力してください");
      return;
    }
    const serializableDays: SerializableDayPlan[] = days.map((d) => ({
      kind: d.kind,
      slots: d.slots.map((s) => ({ exerciseId: s.exerciseId, mode: s.mode, amount: s.amount })),
      jobId: d.jobId,
    }));
    const next = saveWeekPlanTemplate({
      name: trimmedName,
      days: serializableDays,
      sleepQuality,
      carbIntakeGrams,
      selectedSupplementIds,
    });
    setTemplates(next);
    setSelectedTemplateName(trimmedName);
    setTemplateMessage(`「${trimmedName}」として保存しました`);
  }

  function handleLoadTemplate() {
    const template = templates.find((t) => t.name === selectedTemplateName);
    if (!template) return;
    setDays(
      template.days.map((d) => ({
        kind: d.kind,
        jobId: d.jobId,
        slots: d.slots.map((s) => ({ id: nextSlotId++, exerciseId: s.exerciseId, mode: s.mode, amount: s.amount })),
      })),
    );
    setSleepQuality(template.sleepQuality);
    setCarbIntakeGrams(template.carbIntakeGrams);
    setSelectedSupplementIds(template.selectedSupplementIds);
    setTemplateMessage(`「${template.name}」を読み込みました`);
  }

  function handleDeleteTemplate() {
    if (!selectedTemplateName) return;
    const next = deleteWeekPlanTemplate(selectedTemplateName);
    setTemplates(next);
    setTemplateMessage(`「${selectedTemplateName}」を削除しました`);
    setSelectedTemplateName("");
  }

  return (
    <div className="panel">
      <h3 className="section-title">メニューテンプレート</h3>
      {templateMessage && <p className="muted small">{templateMessage}</p>}
      <div className="template-row">
        <input
          type="text"
          placeholder="テンプレート名"
          value={templateName}
          onChange={(e) => setTemplateName(e.target.value)}
        />
        <button type="button" className="add-btn" onClick={handleSaveTemplate}>
          現在の週を保存
        </button>
      </div>
      {templates.length > 0 && (
        <div className="template-row">
          <select value={selectedTemplateName} onChange={(e) => setSelectedTemplateName(e.target.value)}>
            <option value="">テンプレートを選択...</option>
            {templates.map((t) => (
              <option key={t.name} value={t.name}>
                {t.name}
              </option>
            ))}
          </select>
          <button type="button" className="add-btn" disabled={!selectedTemplateName} onClick={handleLoadTemplate}>
            読み込む
          </button>
          <button type="button" className="icon-btn" disabled={!selectedTemplateName} onClick={handleDeleteTemplate}>
            削除
          </button>
        </div>
      )}

      <h3 className="section-title">共通設定</h3>
      <label className="field">
        睡眠品質: {sleepQuality.toFixed(2)}
        <input
          type="range"
          min={0}
          max={1}
          step={0.05}
          value={sleepQuality}
          onChange={(e) => setSleepQuality(Number(e.target.value))}
        />
      </label>
      <label className="field">
        糖質摂取量(g/日)
        <input
          type="number"
          min={0}
          value={carbIntakeGrams}
          onChange={(e) => setCarbIntakeGrams(Number(e.target.value))}
        />
      </label>
      {supplementMaster.supplements.length > 0 && (
        <div className="field">
          使用するサプリ(在庫がある分のみ消費されます)
          <div className="chip-row">
            {supplementMaster.supplements.map((s) => {
              const stock = gameState.economy.supplementInventory[s.id] ?? 0;
              return (
                <button
                  key={s.id}
                  type="button"
                  className={`chip ${selectedSupplementIds.includes(s.id) ? "chip--active" : ""}`}
                  disabled={stock <= 0}
                  onClick={() => toggleSupplement(s.id)}
                >
                  {s.name} (在庫{stock})
                </button>
              );
            })}
          </div>
        </div>
      )}

      <h3 className="section-title">週間スケジュール</h3>
      <button type="button" className="add-btn" onClick={copyMondayToAllDays}>
        月曜の内容を全曜日にコピー
      </button>
      {days.map((day, dayIndex) => (
        <div className="day-card" key={dayIndex}>
          <div className="day-card__header">
            <strong>{DAY_LABELS[dayIndex]}曜日</strong>
            <div className="segmented">
              {(["rest", "train", "job"] as DayKind[]).map((kind) => (
                <button
                  key={kind}
                  type="button"
                  className={day.kind === kind ? "segmented__active" : ""}
                  onClick={() => updateDay(dayIndex, { kind })}
                >
                  {kind === "rest" ? "休養" : kind === "train" ? "トレーニング" : "バイト"}
                </button>
              ))}
            </div>
          </div>

          {day.kind === "train" && (
            <div className="day-card__body">
              {day.slots.map((slot) => {
                const exercise = exerciseMaster.exercises.find((e) => e.id === slot.exerciseId)!;
                const locked = exercise.gymRankRequired > gymRank;
                const timeBased = isTimeBasedExercise(exercise.type);
                return (
                  <div className="slot-row" key={slot.id}>
                    <select
                      value={slot.exerciseId}
                      onChange={(e) => {
                        const nextExercise = exerciseMaster.exercises.find((ex) => ex.id === e.target.value)!;
                        updateSlot(dayIndex, slot.id, {
                          exerciseId: nextExercise.id,
                          amount: isTimeBasedExercise(nextExercise.type) ? 20 : 3,
                        });
                      }}
                    >
                      {exerciseMaster.exercises.map((ex) => (
                        <option key={ex.id} value={ex.id} disabled={ex.gymRankRequired > gymRank}>
                          {ex.name}
                          {ex.gymRankRequired > gymRank ? "(設備不足)" : ""}
                        </option>
                      ))}
                    </select>
                    <select
                      value={slot.mode}
                      onChange={(e) => updateSlot(dayIndex, slot.id, { mode: e.target.value as IntensityMode })}
                    >
                      {(Object.keys(MODE_LABELS) as IntensityMode[]).map((m) => (
                        <option key={m} value={m}>
                          {MODE_LABELS[m]}
                        </option>
                      ))}
                    </select>
                    <input
                      type="number"
                      min={1}
                      className="slot-amount"
                      value={slot.amount}
                      onChange={(e) => updateSlot(dayIndex, slot.id, { amount: Number(e.target.value) })}
                      title={timeBased ? "分" : "セット数"}
                    />
                    <span className="slot-unit">{timeBased ? "分" : "set"}</span>
                    <button type="button" className="icon-btn" onClick={() => removeSlot(dayIndex, slot.id)}>
                      ×
                    </button>
                    {locked && <span className="warn-text">設備不足で実行不可</span>}
                  </div>
                );
              })}
              {day.slots.length < 3 && (
                <button type="button" className="add-btn" onClick={() => addSlot(dayIndex)}>
                  + 種目を追加
                </button>
              )}
            </div>
          )}

          {day.kind === "job" && (
            <div className="day-card__body">
              <select value={day.jobId} onChange={(e) => updateDay(dayIndex, { jobId: e.target.value })}>
                {jobMaster.jobs.map((job) => (
                  <option key={job.id} value={job.id}>
                    {job.name}(¥{job.payYen.toLocaleString()}
                    {job.nightShift ? "・夜勤" : ""})
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>
      ))}

      <label className="field">
        この構成を何週間繰り返すか: {repeatWeeks}週
        <input
          type="range"
          min={1}
          max={MAX_REPEAT_WEEKS}
          step={1}
          value={repeatWeeks}
          onChange={(e) => setRepeatWeeks(Number(e.target.value))}
        />
      </label>
      <button type="button" className="primary-btn" onClick={applyWeek}>
        {repeatWeeks === 1 ? "この週を進める" : `この構成で${repeatWeeks}週間進める`}
      </button>
    </div>
  );
}
