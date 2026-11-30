import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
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

// dist/src/data.js から見て ../../data/*.json を読む（ビルド後もソースの data/ を共有する）
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DATA_DIR = path.resolve(__dirname, "..", "..", "data");

function loadJson<T>(fileName: string): T {
  const raw = readFileSync(path.join(DATA_DIR, fileName), "utf-8");
  return JSON.parse(raw) as T;
}

let exerciseMasterCache: ExerciseMaster | null = null;
let supplementMasterCache: SupplementMaster | null = null;
let jobMasterCache: JobMaster | null = null;
let upgradeMasterCache: UpgradeMaster | null = null;
let sportMasterCache: SportMaster | null = null;

export function loadExerciseMaster(): ExerciseMaster {
  if (!exerciseMasterCache) {
    exerciseMasterCache = loadJson<ExerciseMaster>("exercises.json");
  }
  return exerciseMasterCache;
}

export function loadSupplementMaster(): SupplementMaster {
  if (!supplementMasterCache) {
    supplementMasterCache = loadJson<SupplementMaster>("supplements.json");
  }
  return supplementMasterCache;
}

export function getExercise(id: string): Exercise {
  const master = loadExerciseMaster();
  const found = master.exercises.find((e) => e.id === id);
  if (!found) throw new Error(`exercise not found: ${id}`);
  return found;
}

export function getSupplement(id: string): Supplement {
  const master = loadSupplementMaster();
  const found = master.supplements.find((s) => s.id === id);
  if (!found) throw new Error(`supplement not found: ${id}`);
  return found;
}

export function loadJobMaster(): JobMaster {
  if (!jobMasterCache) {
    jobMasterCache = loadJson<JobMaster>("jobs.json");
  }
  return jobMasterCache;
}

export function getJob(id: string): Job {
  const master = loadJobMaster();
  const found = master.jobs.find((j) => j.id === id);
  if (!found) throw new Error(`job not found: ${id}`);
  return found;
}

export function loadUpgradeMaster(): UpgradeMaster {
  if (!upgradeMasterCache) {
    upgradeMasterCache = loadJson<UpgradeMaster>("upgrades.json");
  }
  return upgradeMasterCache;
}

export function getUpgradeCategory(categoryId: string): UpgradeCategory {
  const master = loadUpgradeMaster();
  const found = master.categories.find((c) => c.id === categoryId);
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
  if (!sportMasterCache) {
    sportMasterCache = loadJson<SportMaster>("sports.json");
  }
  return sportMasterCache;
}

export function getSport(id: string): Sport {
  const master = loadSportMaster();
  const found = master.sports.find((s) => s.id === id);
  if (!found) throw new Error(`sport not found: ${id}`);
  return found;
}
