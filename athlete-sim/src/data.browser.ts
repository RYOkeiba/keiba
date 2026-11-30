/**
 * `data.ts` のブラウザ向け実装。
 *
 * `data.ts` は `node:fs` でJSONマスタを読むため、そのままではVite(ブラウザ)バンドルに含められない。
 * このファイルはVite標準の静的JSON importでマスタを読み込み、`data.ts`と全く同じ関数名・
 * 型シグネチャ・挙動を提供する(ロジックは分岐なし、読み込み方式だけが違う)。
 *
 * `simulate.ts` `economy.ts` `gameState.ts` 等のエンジン本体は相対パス `./data.js` でこのモジュールを
 * importしているが、web側の `vite.config.ts` の `resolve.alias` でその参照先だけを
 * この `data.browser.ts` に差し替える。エンジン本体のソースは一切変更していない。
 */
import exerciseMasterJson from "../data/exercises.json";
import supplementMasterJson from "../data/supplements.json";
import jobMasterJson from "../data/jobs.json";
import upgradeMasterJson from "../data/upgrades.json";
import sportMasterJson from "../data/sports.json";
import type {
  Exercise,
  ExerciseMaster,
  Job,
  JobMaster,
  Sport,
  SportMaster,
  Supplement,
  SupplementMaster,
  UpgradeCategory,
  UpgradeMaster,
  UpgradeTier,
} from "./types.js";

const exerciseMaster = exerciseMasterJson as unknown as ExerciseMaster;
const supplementMaster = supplementMasterJson as unknown as SupplementMaster;
const jobMaster = jobMasterJson as unknown as JobMaster;
const upgradeMaster = upgradeMasterJson as unknown as UpgradeMaster;
const sportMaster = sportMasterJson as unknown as SportMaster;

export function loadExerciseMaster(): ExerciseMaster {
  return exerciseMaster;
}

export function loadSupplementMaster(): SupplementMaster {
  return supplementMaster;
}

export function getExercise(id: string): Exercise {
  const found = exerciseMaster.exercises.find((e) => e.id === id);
  if (!found) throw new Error(`exercise not found: ${id}`);
  return found;
}

export function getSupplement(id: string): Supplement {
  const found = supplementMaster.supplements.find((s) => s.id === id);
  if (!found) throw new Error(`supplement not found: ${id}`);
  return found;
}

export function loadJobMaster(): JobMaster {
  return jobMaster;
}

export function getJob(id: string): Job {
  const found = jobMaster.jobs.find((j) => j.id === id);
  if (!found) throw new Error(`job not found: ${id}`);
  return found;
}

export function loadUpgradeMaster(): UpgradeMaster {
  return upgradeMaster;
}

export function getUpgradeCategory(categoryId: string): UpgradeCategory {
  const found = upgradeMaster.categories.find((c) => c.id === categoryId);
  if (!found) throw new Error(`upgrade category not found: ${categoryId}`);
  return found;
}

export function getUpgradeTier(categoryId: string, tier: number): UpgradeTier {
  const category = getUpgradeCategory(categoryId);
  const found = category.tiers.find((t) => t.tier === tier);
  if (!found) throw new Error(`upgrade tier not found: ${categoryId}#${tier}`);
  return found;
}

export function loadSportMaster(): SportMaster {
  return sportMaster;
}

export function getSport(id: string): Sport {
  const found = sportMaster.sports.find((s) => s.id === id);
  if (!found) throw new Error(`sport not found: ${id}`);
  return found;
}
