# Alpha Factory v1 — offline research
No real bets, no production prediction changes, no automatic promotion. The five
research modules are copied byte-for-byte from ml-ecc-pdca8-9 at 63ebdb68.
See that branch's PDCA_LOG.md for original preregistrations. DB-dependent
collector_depth/postmortem_analyzer remain in the original research branch:
main's race_db is incompatible and remains authoritative.

## Execution and isolation
PRs run synthetic tests only. Scheduled/manual runs on main use separate preparation
and search runners. The former validates the compressed frozen snapshot and splits
at 2025-10-01 (2023–2025 research snapshot assumed); only the pre-cutoff partition
and its manifest cross the artifact boundary. The lockbox is never uploaded to the
search job. The search API rejects unexpected filenames, symlinks, checksum
mismatch, or any date at/after cutoff. Do not download the original release in the
search job. This is process/job isolation, NOT an adversarial security sandbox:
this repository is public, so a publicly released source is not confidential.
For a genuinely blind lockbox, keep the full snapshot and final-period data
in a restricted private data repository/object store with separate reviewer
credentials, only publish pre-cutoff data, and remove search access to the source.
No final-lockbox reviewer or promotion pipeline is implemented.

## Historical cache persistence (manual initial provisioning, owner approval)
From a trusted machine with existing authorized historical cache:
    gzip -c ml_pipeline/.cache/historical_races.json > historical_races.json.gz
    sha256sum historical_races.json.gz > historical_races.json.gz.sha256
After verifying redistribution rights and data contents, upload both files to
a dedicated GitHub Release tagged alpha-factory-data-v1. Never commit the raw
cache, do not re-fetch if the cache is absent, and do not include secrets.
Use a new immutable/versioned snapshot rather than overwriting the asset.
The workflow uses gh release download and verifies SHA-256 before decompressing.
On absence it safely emits SKIPPED_NO_CACHE. This PR creates no release and
downloads no actual race data. Download speed depends on asset size/network.
For public repo use, the full snapshot is visible; prefer a private store if
redistribution or blind review is a concern.

## Model and statistical rules
The independent odds-free softmax baseline uses explicit pre-race inputs and
prior horse/jockey history, strictly separated by date. Freeze model/history at
the earliest 60% date boundary; evaluate on the remaining exploration dates.
This is deliberately simpler and more conservative than PDCA19, which is
preserved separately. Outcome mutation and market mutation audit the model and
decision invariance. No training on the final-period data. The grid is fixed at
three non-overlapping 72-candidate families, condition filters x residual
probability thresholds x unit-stake virtual selection rules. Process pool
parallelizes only evaluation; model fits once plus audit reruns.
Historical final odds are a proxy, NOT timestamped live quotes; dead heats and
incomplete results cannot be accurately settled by this cache, so are excluded
and counted. All verdicts are exploration-only, not real-world profitability.

Holm correction (arbitrary dependence, family-wise) at 0.05/3 per batch,
minimum 100 simulated bets and 30 independent race clusters, gross ROI > 1
after removing ceil(1%) highest-paying bets (stakes removed too), and a
race-cluster bootstrap 95% lower bound > 1. Centered bootstrap p-values are
approximate. The 4999 resamples are deterministic for reproducibility.
Three completed zero-survivor batches set DATA_EXHAUSTED; after three batches
with any survivor, REVIEW_REQUIRED. No re-search of the same family. A changed
snapshot/config requires manual review/reset, not automatic adaptive testing.
Prior state is carried via the most recent successful alpha-factory-summary
artifact (90-day retention); if the latest prior successful run's artifact is absent or expired, search
fails closed instead of restarting. Archive summaries externally before expiry
for durable history. The full PDCA19 selftest is not invoked by this workflow;
only its small statistical smoke test runs, to respect the synthetic-row cap.

## Monitor integration contract
The artifact alpha-factory-summary contains alpha_summary.json, schema 1,
research_key, snapshot_sha256, state, execution, n_hypotheses, n_survivors,
leakage_audit and results; SKIPPED_NO_CACHE may have only schema/execution
if no previous run exists. An approved future deploy_monitor adapter can
download this artifact from the latest successful main alpha-factory run
and render status only. Existing deploy_monitor.yml, exporter and monitor are
intentionally untouched; live display is NOT connected in this PR.
The research runner has no dependency on production methods, data/races, scripts or race_db. The separately approved builder reuses the existing read-only historical parsers and rate limiter, and the monitor adapter is display-only.


## Automated historical snapshot build (follow-up)
Open Actions > build alpha historical data > Run workflow on main. Select
source_authorized only after verifying that the source permits automated
collection, retention and public redistribution of this data. The owner must
make this determination; the workflow does not bypass source access controls.
With auto_continue enabled the workflow dispatches the next bounded chunk
(up to 180 runs per chain) and dispatches alpha_factory after publication.
If dispatch is unavailable or an error occurs, use Run workflow to resume.

- 36 monthly partitions, including weekdays; all 1096 calendar dates
  (2023–2025) checked, using existing historical parsers and 2-second minimum
  interval in a single serial process. Each job uses at most 150 requests
  and a 600-second soft deadline, with a 20-minute hard job timeout.
- A successfully uploaded monthly checkpoint is durable in draft Release
  alpha-factory-data-build-v1. Do not publish it. State is written atomically
  after each response; a hard runner failure may lose only the unuploaded
  current chunk. Immutable checkpoint names include run ID and attempt.
- Existing checkpoint races and optional cached historical_races.json are
  reused. A trusted prior cache can also be uploaded as the gzip asset
  seed-historical_races.json.gz to the draft checkpoint release.
- On HTTP or parse failure, checkpoint then stop; inspect logs before
  manually resuming. No retries to circumvent rate limits or access blocks.
  Source HTML/coverage is not verified against live data by PR tests.
- Publish only after every date and discovered race ID is accounted for,
  no duplicates and at least 9,000 total/2,800 per year. These are sanity
  floors, not proof of completeness or an exact 9,601-race guarantee.
  Final release assets: historical_races.json.gz, its .sha256, coverage.json.
  Partial final publication remains a draft and can be resumed after byte
  comparison; an existing published snapshot is never overwritten.
- A public full-history release cannot be a confidential final lockbox.
  The research job is isolated at artifact/runner level, not against an
  adversarial researcher. A truly blind final review requires separately
  permissioned data storage and a different credential boundary.

## Monitor integration
On main alpha-factory completion, deploy_monitor runs (including a failed
run, whose last attempt is visible). The monitor fetches only the newest
successful main research artifact, validates/normalizes its JSON and never
executes artifact contents. Missing, invalid, skipped, and stale summaries
are explicit states. The Evolution tab shows last run time in JST,
hypothesis counts, survivors and stop status. Existing fallback dashboard
is preserved; alpha is attached after existing validation. No predictions
or promotion decisions are made by the display layer.
