import type { IntensityMode } from "./engine";

const STORAGE_KEY = "athlete-sim:weekPlanTemplates:v1";

export type SerializableDayKind = "rest" | "train" | "job";

export interface SerializableSlot {
  exerciseId: string;
  mode: IntensityMode;
  amount: number;
}

export interface SerializableDayPlan {
  kind: SerializableDayKind;
  slots: SerializableSlot[];
  jobId: string;
}

export interface WeekPlanTemplate {
  name: string;
  days: SerializableDayPlan[];
  sleepQuality: number;
  carbIntakeGrams: number;
  selectedSupplementIds: string[];
}

/** PDCA#6: 週間メニューのテンプレート保存/読み込み。GameState(セーブデータ)とは別の
 * localStorageキーで管理する(プレイ状態ではなくUI側の便利機能のため)。 */
export function loadWeekPlanTemplates(): WeekPlanTemplate[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function persist(templates: WeekPlanTemplate[]): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(templates));
}

/** 同名のテンプレートがあれば上書きする */
export function saveWeekPlanTemplate(template: WeekPlanTemplate): WeekPlanTemplate[] {
  const templates = loadWeekPlanTemplates().filter((t) => t.name !== template.name);
  templates.push(template);
  persist(templates);
  return templates;
}

export function deleteWeekPlanTemplate(name: string): WeekPlanTemplate[] {
  const templates = loadWeekPlanTemplates().filter((t) => t.name !== name);
  persist(templates);
  return templates;
}
