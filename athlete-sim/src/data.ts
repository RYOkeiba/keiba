import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import type { Exercise, ExerciseMaster, Supplement, SupplementMaster } from "./types.js";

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
