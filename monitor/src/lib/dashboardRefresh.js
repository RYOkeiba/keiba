const FILES = [
  ["base", "dashboard_data.json", false],
  ["supplement", "historical_supplement.json", true],
  ["local", "local_races.json", true],
  ["receipts", "local_cycle_receipts_validated.json", true],
  ["manifest", "local_ledger_provenance.json", true],
  ["heartbeat", "local_cycle_heartbeat.json", true],
];
const DATA_KEYS = ["base", "supplement", "local", "receipts"];
const sha1 = (value) => typeof value === "string" && /^[0-9a-f]{40}$/.test(value);
const sha256 = (value) => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
const id = (value) => typeof value === "string" && /^[1-9]\d{0,20}$/.test(value);
const record = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const finiteDate = (value) => typeof value === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(value) &&
  Number.isFinite(Date.parse(value));

function publication(json, hasLedger) {
  if (!json) return { status: hasLedger ? "unverified" : "not_published" };
  const { schema_version, ledger_file, ledger_sha256, ledger_blob_sha, ledger_source_commit, source_commit,
    deploy_run_id, deploy_run_attempt, local_cycle_run_id, local_cycle_run_attempt, bundle_prepared_at, receipts_sha256, heartbeat_sha256 } = json;
  const cycleKnown = id(local_cycle_run_id) && id(local_cycle_run_attempt);
  if (schema_version !== 1 || ledger_file !== "local_races.json" || !sha256(ledger_sha256) ||
      !sha1(ledger_blob_sha) || !sha1(ledger_source_commit) || !sha1(source_commit) ||
      !id(deploy_run_id) || !id(deploy_run_attempt) ||
      (!cycleKnown && !(local_cycle_run_id === null && local_cycle_run_attempt === null)) ||
      (bundle_prepared_at != null && !finiteDate(bundle_prepared_at)) ||
      (receipts_sha256 != null && !sha256(receipts_sha256)) ||
      (heartbeat_sha256 != null && !sha256(heartbeat_sha256))) {
    throw new Error("地方の公開証跡が不正");
  }
  return {
    status: "verified",
    ledger_sha256, ledger_source_commit, source_commit, deploy_run_id, deploy_run_attempt,
    local_cycle_run_id, local_cycle_run_attempt, bundle_prepared_at: bundle_prepared_at ?? null,
    receipts_sha256: receipts_sha256 ?? null, heartbeat_sha256: heartbeat_sha256 ?? null,
  };
}

const hex = (bytes) => Array.from(new Uint8Array(bytes), (value) => value.toString(16).padStart(2, "0")).join("");
const digest = (bytes) => globalThis.crypto.subtle.digest("SHA-256", bytes).then(hex);

function validateInput(key, json) {
  if (!record(json)) throw new Error("公開データ形式が不正: " + key);
  switch (key) {
    case "base":
      if (!record(json.timeline) || !Array.isArray(json.timeline.races) ||
          !Array.isArray(json.results) || !Array.isArray(json.picks)) {
        throw new Error("中央モニターの形式が不正");
      }
      break;
    case "local":
    case "supplement":
      if (!Array.isArray(json.races)) throw new Error("レース一覧の形式が不正: " + key);
      break;
    case "receipts":
      if (json.version !== 1 || !record(json.races)) throw new Error("地方の証跡一覧が不正");
      break;
  }
  return json;
}

export function createDashboardLoader({ merge, fetcher = fetch, hash = digest, now = Date.now }) {
  let lastRaw = null;
  let previous = null;
  const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
  const read = async ([key, file, optional], signal) => {
    // JSON-only Accept prevents SPA preview servers from returning index.html for missing optional files.
    const resp = await fetcher("./" + file, {
      headers: { Accept: "application/json" }, cache: "no-store", credentials: "omit", redirect: "error", signal,
    });
    if (resp.status === 404 && optional) return [key, null];
    if (!resp.ok) throw new Error(file + " HTTP " + resp.status);
    const bytes = await resp.arrayBuffer();
    const raw = decoder.decode(bytes);
    const media = resp.headers.get("content-type")?.split(";")[0].trim().toLowerCase();
    // Some static hosts serve the HTML shell on optional-file paths even with Accept: application/json.
    if (optional && media === "text/html" && /^\s*<(?:!doctype\s+html|html)(?:\s|>)/i.test(raw)) return [key, null];
    return [key, { raw, bytes }];
  };
  return async (signal) => {
    const settled = await Promise.allSettled(FILES.map((entry) => read(entry, signal)));
    if (signal.aborted) throw signal.reason ?? new Error("中断");
    const failed = settled.find((item) => item.status === "rejected");
    if (failed) throw failed.reason;
    const entries = settled.map((item) => item.value);
    const files = Object.fromEntries(entries);
    const raw = Object.fromEntries(entries.map(([key, value]) => [key, value?.raw ?? null]));
    // A transient missing object must not erase previously displayed records.
    for (const key of [...DATA_KEYS, "manifest", "heartbeat"]) {
      if (lastRaw?.[key] != null && raw[key] == null) throw new Error("前回の公開データが未着: " + key);
    }
    const parse = (key) => files[key] == null ? null : validateInput(key, JSON.parse(raw[key]));
    const provenance = !previous || raw.manifest !== lastRaw.manifest || Boolean(files.local) !== Boolean(lastRaw.local)
      ? publication(parse("manifest"), Boolean(files.local))
      : previous.publication;
    if (provenance.status === "verified") {
      if (!files.local) throw new Error("公開台帳が未着");
      const previousBuild = Date.parse(previous?.publication.bundle_prepared_at);
      const nextBuild = Date.parse(provenance.bundle_prepared_at);
      if (Number.isFinite(previousBuild) && (!Number.isFinite(nextBuild) || nextBuild < previousBuild)) {
        throw new Error("前回より古い公開データを受信");
      }
      if (!previous || raw.local !== lastRaw.local || provenance.ledger_sha256 !== previous.publication.ledger_sha256) {
        if (await hash(files.local.bytes) !== provenance.ledger_sha256) throw new Error("地方台帳と公開証跡が不一致");
      }
      if (provenance.receipts_sha256 != null && (!previous || raw.receipts !== lastRaw.receipts ||
          provenance.receipts_sha256 !== previous.publication.receipts_sha256)) {
        if (!files.receipts || await hash(files.receipts.bytes) !== provenance.receipts_sha256) {
          throw new Error("地方の検証証跡が公開記録と不一致");
        }
      }

      if (provenance.heartbeat_sha256 != null && (!previous || raw.heartbeat !== lastRaw.heartbeat ||
          provenance.heartbeat_sha256 !== previous.publication.heartbeat_sha256)) {
        if (!files.heartbeat || await hash(files.heartbeat.bytes) !== provenance.heartbeat_sha256) {
          throw new Error("地方の実行記録が公開証跡と不一致");
        }
      }
    }
    const dataChanged = previous == null || DATA_KEYS.some((key) => raw[key] !== lastRaw[key]);
    const data = dataChanged
      ? { ...merge(...DATA_KEYS.map(parse)), fetched_at: new Date(now()).toISOString() }
      : previous.data;
    let cycle = previous?.cycle ?? null;
    if (!previous || raw.heartbeat !== lastRaw.heartbeat) {
      const heartbeat = parse("heartbeat");
      cycle = finiteDate(heartbeat?.finished_at) ? { finished_at: heartbeat.finished_at } : null;
    }
    if (signal.aborted) throw signal.reason ?? new Error("中断");
    lastRaw = raw;
    previous = { data, publication: provenance, cycle };
    return previous;
  };
}

export function startVisibleRefresh({ load, onSuccess, onError, doc = document, win = window,
  intervalMs = 60_000, timeoutMs = 15_000, focusGuardMs = 1_000, clock = Date.now,
  setTimer = setTimeout, clearTimer = clearTimeout, }) {
  let stopped = false;
  let timer = null;
  let deadline = null;
  let controller = null;
  let lastStarted = -Infinity;

  function cancelTimer() {
    if (timer !== null) clearTimer(timer);
    timer = null;
  }
  const visible = () => doc.visibilityState !== "hidden";
  function schedule() {
    cancelTimer();
    if (!stopped && visible()) timer = setTimer(refresh, intervalMs);
  }
  function refresh() {
    if (stopped || !visible() || controller) return;
    cancelTimer();
    lastStarted = clock();
    const request = new AbortController();
    controller = request;
    deadline = setTimer(() => request.abort(new Error("取得がタイムアウトしました")), timeoutMs);
    void Promise.resolve()
      .then(() => {
        if (request.signal.aborted) throw request.signal.reason;
        return load(request.signal);
      })
      .then((result) => {
        if (stopped || controller !== request) return;
        if (request.signal.aborted) throw request.signal.reason;
        onSuccess(result);
      })
      .catch((err) => {
        if (!stopped && controller === request) onError(err);
      })
      .finally(() => {
        if (stopped || controller !== request) return;
        clearTimer(deadline);
        deadline = null;
        controller = null;
        schedule();
      });
  }
  function resume() {
    if (!visible()) cancelTimer();
    else if (clock() - lastStarted >= focusGuardMs) refresh();
    else if (!controller && timer === null) schedule();
  }

  doc.addEventListener("visibilitychange", resume);
  win.addEventListener("focus", resume);
  refresh();
  return () => {
    stopped = true;
    cancelTimer();
    if (deadline !== null) clearTimer(deadline);
    controller?.abort();
    doc.removeEventListener("visibilitychange", resume);
    win.removeEventListener("focus", resume);
  };
}
