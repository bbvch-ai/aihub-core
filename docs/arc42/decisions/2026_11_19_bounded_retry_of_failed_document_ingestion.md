# Bounded Retry of Failed Document Ingestion, Counted per Pipeline Version

## Context

The ingestion pipeline materializes a document's `documents`, `nodes` and `summary_nodes` partitions with
`AutomationCondition.eager()`, which fires when the file's data version (`{updated}-{hash}`) changes. A failed run
changes nothing, so a failed document never ran again: its partition stayed failed, the knowledge list showed it as
"Processing" like a document still in flight, and the only way out was re-uploading the same bytes to bump the file's
modification time. That is what happened after a bug in `chunk_ref_doc_into_nodes` was fixed: the documents it had
failed stayed failed.

## Decision Drivers

- **A failure is retried without the file changing**, and a fixed pipeline bug recovers what it failed, with no
  re-upload.
- **A deterministic failure stops.** An unparseable file or a model that rejects every chunk must not run every tick.
- **The knowledge list tells a failed document from one in progress.**
- **No new state store.** The platform already has two convergent work queues read by sensors (`deleting` for teardown,
  `classification_requested_at` for the classification backfill), with run keys numbered by attempt.

## Decision

1. **A sensor, not an automation condition.** `FailedIngestionRetrySensorFor_{ingestor}` reads each asset's partition
   statuses from Dagster's status cache (one call per asset) and, for every partition of a database this ingestor
   owns, takes the earliest asset that failed. It requests that asset alone, so automation carries the rest of the chain
   as it does for a new file. An automation condition has no per-partition attempt count, which a bound needs. A
   partition whose newest run succeeded is left alone: that run materialized an upstream asset (a changed file's
   re-parse) while a downstream one still shows the old failure, and automation runs the downstream asset next.
2. **A failure starts at the latest run the sensor did not request.** That is the automation run a new or changed file
   triggered, or a run launched by hand. Retries tag their runs with that origin, so a file that changes and fails again
   starts over.
3. **The budget is counted per pipeline version.** Retries carry the installed `swiss-ai-hub-pipeline` version, and only
   retries of the current version count against `DOCUMENT_INGESTION_MAX_RETRIES` (3). A release therefore retries every
   document an earlier one gave up on, which is how a bug fix recovers its documents. A document that cannot be ingested
   costs at most that many runs per release.
4. **Backoff.** A retry waits `DOCUMENT_INGESTION_RETRY_BACKOFF_MINUTES` (10) after the latest attempt ended. Retries
   run at priority -1, below new uploads and observations, and at most 50 are requested per tick.
5. **The sensor writes the failure to the document's record.** `RefDoc.record_ingestion_failure` sets
   `ingestion_failed_attempts`, `ingestion_failed_at` and `ingestion_gave_up` on a pending document only, and only
   when the record is dated strictly before the failed attempt started (to the second, rounded down): a re-upload
   resets and re-dates the record, even while the old run is still going, and until its new run starts Dagster still
   reports the old failure, which that run never saw. A successful parse rewrites the record, `mark_ingested` and a
   re-upload clear the fields, and so does the sensor while a run it did not request is queued or running, which is
   what resets a file that changed at its source. A synced file that never parsed has no record, so the sensor
   inserts a placeholder carrying the failure (`create_failed_placeholder`); placeholders are insert-only, because
   MongoEngine's `save()` of a document with an id replaces any record holding it. The API derives `ingestion_state`
   (`ingested`, `processing`, `retrying`, `failed`) from them. A record that cannot be written (an unreachable
   database, a namespace collision while inserting the placeholder) is logged and skipped, and the retry is still
   requested: the record is what the list shows, the retry is the work, and one document must not stop every other
   document of the ingestor from being retried.
6. **No manual "reprocess" action.** With the budget per version, the case it was meant for (a fixed bug) recovers by
   itself. An outage longer than the retries also leaves documents failed until the next release or a re-upload;
   a per-document action can follow if that proves common.

## Consequences

- `processing` covers both waiting for and running an attempt. Telling them apart would need a write when a run starts,
  and a successful parse rewrites the whole record.
- A fix shipped without a version bump (a local rebuild) grants no new budget; re-upload, or launch the partition by
  hand, which starts a new failure.
- After a release, every given-up document is retried once more, at low priority, up to 50 per minute.
- The knowledge list stops polling a failed row, so a row whose file changed at its source shows `processing` only
  after a reload.
- The sensor reads all unfinished runs and the ingestor's databases once per tick, and up to 100 runs plus the
  document's record per failed partition. Given-up partitions are read every tick until their file changes or the next
  release, so a tick's work grows with the number of files that can never be ingested. Skipping a partition that gave
  up and has had no new run since needs the record to name the failure and version it gave up on; that is left for
  when the number of such files makes ticks slow.

## Amendment 2026-12-10: Canceled and Dropped Runs

Dagster marks a partition failed only when its run ended in `FAILURE`. An automation backfill reloads its assets from
the code location on every daemon pass, so a code location restart fails it, and Dagster then cancels every run the
backfill still had queued. That leaves the partition missing, and so does a backfill that fails before it creates the
downstream run. The sensor never saw either: a production code server restarting under CPU starvation failed the
automation backfills, Dagster canceled their queued runs, and 945 documents were left parsed but never embedded, shown
as "Processing" with no retry and no failure.

- **Missing counts like failed.** For each partition the sensor takes the earliest asset that failed or was never
  materialized, and the run history decides. No run at all, or one still going, is left to automation, as before. A
  run Dagster canceled because its backfill failed (the run's `dagster/backfill` backfill is `FAILING` or `FAILED`) is
  a failed attempt with the same budget and record.
- **A cancel made by hand is given up.** Any other canceled run, whether someone canceled the run or the backfill it
  belonged to, was stopped on purpose, for example a file starving the code server. Retrying it would undo that, so the
  sensor shows the document as failed at once and does not retry it until the file changes or someone runs it again.
  With automation requesting runs rather than backfills, most canceled runs are of this kind.
- **A success counts only within the backoff.** A partition whose newest run succeeded is left to automation for
  `DOCUMENT_INGESTION_RETRY_BACKOFF_MINUTES` after that run ended; after that, automation has dropped the next asset and
  it is retried from that success. The backoff stands in for "automation would have acted by now": if the automation
  sensor lags behind by more than that, both request the asset. Both writes are upserts, so the cost is the work done
  twice, and a duplicate that fails counts against the budget. That success also belongs to the failure's runs, so a
  successful retry followed by a dropped next asset counts against the budget too; a chain that keeps getting dropped
  can therefore give up although every run succeeded.
- **An asset without statuses ends the scan.** Dagster returns no statuses for an asset it has no status cache for.
  Reading that as every partition missing would, with the rule above, re-request the whole corpus, so the sensor logs it
  and does not scan that asset or the ones after it.
- **Cost.** Every partition with a missing asset now costs one run-history read (up to 100 runs) per tick, as a failed
  one does. A new upload is read only until automation queues it. Partitions that gave up are read until their file
  changes or the next release, as failed ones already were, and so are partitions with a missing asset but no runs left
  (run-storage retention deleted them): the decider leaves those to automation, so they are read every tick. Skipping a
  partition whose history came back empty is left for when the backlog makes ticks slow.
- **Not covered.** A changed file whose new `nodes` run was canceled while an older materialization exists still shows
  that asset as materialized, so the document stays "Processing" until the file changes again.
