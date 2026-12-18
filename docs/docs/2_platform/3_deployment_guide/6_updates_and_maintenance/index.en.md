---
title: Updates & Maintenance
---

# Updates and maintenance

## Architecture

The Swiss AI Hub separates core platform components from customer-specific code. The core platform (this repository)
contains shared foundation components like API, Web, Dagster, and Bot. Customer repositories contain custom agents,
pipelines, and processes. Both use independent semantic versioning and can be updated separately.

Customer code pins to a specific core version through `pyproject.toml`:

```toml
[project.dependencies]
swiss-ai-hub = { git = "https://github.com/bbvch-ai/aihub-core.git", tag = "v1.2.3" }
```

This means core updates don't automatically affect customer deployments. Customers control when they adopt new core
versions.

______________________________________________________________________

## Versioning

The core platform uses semantic versioning:

- Major (X.0.0): Breaking changes and architectural updates
- Minor (0.X.0): New features, backward-compatible changes
- Patch (0.0.X): Bug fixes and security patches

Three version tags are available:

| Tag       | Description              | Stability |
| --------- | ------------------------ | --------- |
| `latest`  | Latest stable release    | High      |
| `nightly` | Latest development build | Medium    |
| `v1.2.3`  | Specific version tag     | Highest   |

Customer code uses its own independent version numbers.

### Release process

When a PR merges to `main` with a version label (`major`, `minor`, or `patch`), CI/CD computes the new version, creates
a Git tag, and builds all affected services. Docker images are published to `ghcr.io/bbvch-ai/aihub-core/*` with the
version tag. A changelog is generated automatically.

Each release also publishes self-contained deployment bundles as GitHub Release assets:

- `swissaihub-<version>.tar.gz` — CPU-only deployment bundle
- `swissaihub-<version>-gpu.tar.gz` — GPU-enabled deployment bundle

These bundles contain everything needed to deploy: `docker-compose.yml` with version-pinned image tags, all service
configuration files, an `.env.template` with placeholder secrets, and a `setup-env.sh` script that generates a `.env`
file with cryptographically secure random values for all passwords, tokens, and signing keys.

Example core images:

```
ghcr.io/bbvch-ai/aihub-core/api:v1.2.3
ghcr.io/bbvch-ai/aihub-core/dagster:v1.2.3
ghcr.io/bbvch-ai/aihub-core/web:v1.2.3
```

Customer code follows the same CI/CD pattern:

```
ghcr.io/bbvch-ai/aihub-core-<customer>/agent:v1.2.3
ghcr.io/bbvch-ai/aihub-core-<customer>/pipeline:v1.2.3
```

Browse all releases at [github.com/bbvch-ai/aihub-core/releases](https://github.com/bbvch-ai/aihub-core/releases).

______________________________________________________________________

## Updates

### Core platform updates

Download the new release bundle from [GitHub Releases](https://github.com/bbvch-ai/aihub-core/releases) and extract it
alongside your current deployment:

```bash
# Download the new version
VERSION="v1.3.0"
curl -L "https://github.com/bbvch-ai/aihub-core/releases/download/${VERSION}/swissaihub-${VERSION}.tar.gz" \
  | tar -xz -C /tmp/swissaihub-update

# Copy your existing .env into the new bundle
cp .env /tmp/swissaihub-update/.env

# Review any new environment variables added in the release
diff <(grep -oP '^[A-Z_]+=' .env.template) <(grep -oP '^[A-Z_]+=' /tmp/swissaihub-update/.env.template)

# Replace the deployment files
cp -r /tmp/swissaihub-update/* .

# Pull new images and restart
docker compose pull
docker compose up -d
```

A release that carries a data migration backs up the document database before it migrates, see
[Releases that carry a data migration](#releases-that-carry-a-data-migration).

Backward-compatible updates (patch and minor versions) only require pulling new images and restarting. The release
bundle's `docker-compose.yml` already references the correct version-pinned image tags. Customer code continues running
unchanged.

Major core updates with breaking changes require coordinated updates. Customer code must be updated to work with the new
core version. Both core and customer code are updated together during a maintenance window.

### New storage buckets

`seaweedfs-init` creates every missing SeaweedFS bucket each time it runs, and `docker compose up -d` starts it again on
every run, so the update above creates the buckets a release adds. Only an update that starts selected services, such as
`docker compose up -d <service>` or `--no-deps`, skips it. Then run it yourself:

```bash
docker compose up seaweedfs-init
```

A missing bucket fails at runtime, not at startup. Without the `parse-cache` bucket, every MinerU document parse fails
with `NoSuchBucket`. Office documents are still parsed, only without the cache, so every read converts them again and
logs a warning. The bucket caches parsed documents by content hash, and entries expire after 7 days. An expired entry is
parsed again, so nothing needs a backup.

The `sandbox-files` bucket holds the one-way mirror of every user's code-sandbox home (the files behind **My Files**).
It is created the same way, and needs `SANDBOX_MIRROR_S3_ACCESS_KEY`, `SANDBOX_MIRROR_S3_SECRET_KEY`,
`SANDBOX_MIRROR_INTERVAL_SECONDS` and `SANDBOX_MIRROR_MAX_HOME_MB` in your `.env` (the review step above shows them). An
`.env` from an earlier release lacks `SANDBOX_MIRROR_MAX_HOME_MB`; add it (empty copies every home in full, as before).
The mirror uses an S3 identity limited to this bucket, so recreate `seaweedfs-s3` for the identity to take effect. Files
deleted or overwritten in the sandbox are kept under `.deleted/` for 7 days.

### Bucket expiry

Four locations expire on their own: `dagster` after 1 day, and `parse-cache`, `sandbox-files/.deleted/` and
`agent-files` after 7 days. The one-shot `seaweedfs-ttl-init` service writes these as SeaweedFS filer TTL rules each
time it runs, and starting `seaweedfs-init` starts it too, so `docker compose up seaweedfs-init` applies them as well.
Its log lists every rule it verified:

```bash
docker compose logs seaweedfs-ttl-init
```

If a rule could not be written, the service shows as `Exited (1)` and its log names the missing rule. The rest of the
stack still starts, but objects written until the next successful run never expire. Rerun it once the filer is
reachable:

```bash
docker compose up seaweedfs-ttl-init
```

An object's expiry is fixed when it is written. Changing a rule affects new objects only.

::: warning
Never apply an S3 lifecycle configuration (`put-bucket-lifecycle-configuration`) to these buckets. Since SeaweedFS 4.32,
lifecycle configurations expire objects only through an admin and worker service the platform does not run, and since
4.24 applying one deletes the TTL rule SeaweedFS 4.01 created for that bucket, so nothing written afterwards expires.
See ADR `2026_10_27_bucket_expiry_via_filer_ttl`.
:::

### SeaweedFS master state

The master keeps the cluster's identity in its data directory. If that directory is lost, or restored from a different
point in time than the volume data, the master stops creating volumes as soon as a volume server reports the identity it
knew, and writes fail once the existing volumes are full. After checking that no data is missing, resume volume
creation:

```bash
docker compose exec seaweedfs-master sh -c 'echo volume.growth.resume | weed shell -master=localhost:9333'
```

Snapshot all `seaweedfs-*` volumes and etcd together before upgrading SeaweedFS, and restore them together.

### LiteLLM spend log retention

LiteLLM's spend log keeps no prompt or response text by default, and deletes its per-request rows after a number of days
each deployment sets. Add both keys to your `.env` before `docker compose up -d`:

- `LITELLM_STORE_PROMPTS_IN_SPEND_LOGS='false'`. Set `true` only if your data processing agreement covers storing the
  text of prompts and answers.
- `LITELLM_SPEND_LOG_RETENTION_DAYS='90'`, in whole days and without a unit. Choose the number your data processing
  agreement names. Deployments that need the per-request rows for longer must set it before upgrading.

A wrong retention value does not stop LiteLLM from starting. An empty value or one that is not a number turns the
cleanup off, and LiteLLM only logs a warning when the job runs. LiteLLM reads only the leading number and unit, so a
unit changes the meaning: `90d` is still 90 days, but `90h` keeps 90 hours. After the first night, check that the value
was accepted; no output means it was:

```bash
docker compose logs litellm 2>&1 | grep "Invalid maximum_spend_logs_retention_period"
```

The job runs every night at 02:00 (UTC unless the container sets `TZ`) and deletes every row older than the retention.
Before this release the cleanup almost never ran, because it counted 30 days from each LiteLLM restart, so the first
nights clear a backlog, at most about 500,000 rows per night. A night the job could not finish logs a warning
`Spend log cleanup run finished: outcome=budget_exhausted` (or `outcome=batch_cap_reached`), and the next night
continues. A night LiteLLM is not running at 02:00 is skipped, and the next run deletes everything that expired
meanwhile. To estimate how many nights the backlog takes, run this query with your deployment's retention in place of
`90`, the default:

```bash
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d litellm -tA' <<'SQL'
select count(*) as rows_to_delete, ceil(count(*) / 500000.0) as nights
from "LiteLLM_SpendLogs" where "startTime" < now() - interval '90 days';
SQL
```

Deleted rows also leave the **Logs** page of the LiteLLM UI, which then shows only the days within the retention. The
usage views and cost reports read LiteLLM's daily totals, which the job never deletes.

With `LITELLM_LOG=INFO` set on the `litellm` service, LiteLLM also logs
`Spend log cleanup scheduled with cron: 0 2 * * *` at startup and `Spend log cleanup run finished: outcome=completed`
once a night's run deleted everything that had expired. Without it, only the warnings above appear.

Rows written before the upgrade keep their prompts and answers until they are older than the retention, and backups hold
copies for `BACKUP_RETENTION_DAYS`. Postgres reuses the space of deleted rows but does not return it to the disk.

### OpenWebUI 0.12.5

The release that moves OpenWebUI from 0.11.4 to 0.12.5 changes OpenWebUI's database on first start. An older OpenWebUI
cannot run against it afterwards, and going back to 0.11.4 means restoring the database. Before `docker compose up -d`:

1. Back up OpenWebUI's database:

   ```bash
   docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -Fc openwebui' > openwebui-before-0.12.5.dump
   ```

2. List OpenWebUI's own Milvus collections. Collections without the `open_webui_` prefix belong to the knowledge
   databases and are not touched.

   ```bash
   docker compose exec open-webui sh -c 'curl -s -X POST "$MILVUS_URI/v2/vectordb/collections/list" \
     -H "Authorization: Bearer $MILVUS_TOKEN" -H "Content-Type: application/json" \
     -d "{\"dbName\":\"$MILVUS_DB\"}"' | grep -o 'open_webui_[a-z0-9_]*'
   ```

   On its first start, OpenWebUI copies each of these into a new collection and only finishes starting once every copy
   is done. If the list is not empty, back up Milvus as well, and let the first start run a single OpenWebUI worker:
   every worker starts the copy, and the eight workers of a production deployment could drop each other's copies. Create
   `openwebui-one-worker.yml` next to `docker-compose.yml`:

   ```yaml
   services:
     open-webui:
       environment:
         UVICORN_WORKERS: "1"
   ```

   Then start OpenWebUI alone, wait until it is healthy, and continue with the full update:

   ```bash
   docker compose pull
   docker compose -f docker-compose.yml -f openwebui-one-worker.yml up -d --wait open-webui
   docker compose up -d
   ```

`docker compose up -d` stops the old OpenWebUI container before it starts the new one, which the migrations require:
never run two OpenWebUI versions against the same database at once.

After the update:

- Users who never picked a language now start in English, whatever their browser's language. `openwebui-init` moves a
  default language of `de` stored by earlier releases to `en-US`. Users pick theirs under **Settings > General**.
- A browser that opened the chat in the days before the update can still load the previous OpenWebUI from its cache. A
  hard reload (`Ctrl+Shift+R`, or `Cmd+Shift+R` on macOS) loads the new one. From 0.12.5 on, OpenWebUI tells browsers to
  check for a newer page on every visit, so later updates no longer need this.

### Customer code updates

Customer code can be updated independently when the core version pin remains unchanged. Update the customer image tags
in `docker-compose.yml`, pull the new images, and restart the customer services.

When customer code adopts a new core version, update the core version pin in `pyproject.toml`, rebuild the customer
images, then deploy both core and customer updates together.

______________________________________________________________________

## Rollbacks

### VM snapshots

VM snapshots capture the entire system state. Rollback restores the complete VM from a pre-update snapshot, returning
all services to their previous state at once.

### Version tags

If data remains compatible with the previous version, rollback by downloading the previous release bundle, restoring
your `.env` file, and restarting:

```bash
# Download the previous version's bundle
PREVIOUS="v1.2.3"
curl -L "https://github.com/bbvch-ai/aihub-core/releases/download/${PREVIOUS}/swissaihub-${PREVIOUS}.tar.gz" \
  | tar -xz -C /tmp/swissaihub-rollback

# Restore previous compose and configs, keep your .env
cp .env /tmp/swissaihub-rollback/.env
cp -r /tmp/swissaihub-rollback/* .

# Roll back
docker compose pull
docker compose up -d
```

Core and customer code can be rolled back independently if they were updated separately. If both were updated together,
roll back core first, then customer code.

::: warning Services with forward-only migrations cannot be rolled back this way
"If data remains compatible" is the operative condition, and it does not hold for every service. Langfuse applies
forward-only Postgres and ClickHouse migrations on startup, so once an update has run them, downloading the previous
bundle restores the older **binaries** against the newer **schema**. There is no supported downgrade path.

Restoring a pre-update backup is not a rollback either: the restore validates only that the expected artifacts are
present, carries no schema-version stamp, and reverts Postgres and ClickHouse independently with no cross-consistency
check and no post-restore migration step.

Before updating a release that bumps Langfuse, take a backup you are willing to treat as one-way, and plan forward
recovery rather than rollback.
:::

### Releases that carry a data migration

Some releases change the shape of stored platform data. Their data migrations run in the one-shot `migrate` service,
which every other service waits for, so a migration runs once per update and a failed one stops `docker compose up`
before anything serves traffic. Downloading the previous bundle rolls back the code, not the data, so these releases
need the steps below. They apply from the first release that ships the `migrate` service; earlier releases have none,
and the steps under [Version tags](#version-tags) apply. The reasoning behind each rule is in ADR
[`2026_09_22_migrate_from_mongoengine_to_beanie`](/arc42/decisions/2026_09_22_migrate_from_mongoengine_to_beanie.md),
under its 2026-12-07 amendment.

#### The pre-migration backup

When an update has migrations to apply, the platform first backs up the document database (FerretDB) to the backup
bucket, then migrates, then starts the services. Nothing else runs meanwhile, so the backup needs no downtime beyond the
update itself, and an update with nothing to migrate takes no backup. These backups are kept apart from the daily
backups (see [Backup and Recovery](../4_backup_and_recovery/)) and do not appear in `full_restore_job`.

If dumping the document database on every such update takes too long for your deployment, set
`MIGRATION_PRE_BACKUP_ENABLED=false` in `.env` and take your own backup before each update, for example a VM snapshot or
a `backup_job` run. `migrate` then refuses to apply migrations until you confirm that backup for the run:

```bash
docker compose run --rm -e MIGRATION_BACKUP_CONFIRMED=true migrate
docker compose up -d
```

#### Rolling back

Roll back in this order. The backward migrations live in the **newer** release, so they run before its files are
replaced:

```bash
# 1. With the newer release still in place, undo its migrations back to the version you return to
PREVIOUS="v1.2.3"
docker compose run --rm migrate rollback --to-version "${PREVIOUS}"

# 2. Then deploy the previous bundle as under "Version tags"
curl -L "https://github.com/bbvch-ai/aihub-core/releases/download/${PREVIOUS}/swissaihub-${PREVIOUS}.tar.gz" \
  | tar -xz -C /tmp/swissaihub-rollback
cp .env /tmp/swissaihub-rollback/.env
cp -r /tmp/swissaihub-rollback/* .
docker compose pull
docker compose up -d
```

`rollback` changes nothing and exits with an error when no version is given, when the version is not a tagged release
(nightly builds are not rollback targets), or when a migration in between cannot be undone. The last case is a release
that dropped data the older version still reads: the platform ships such a change one release after the code stops
reading the field, so rolling back one release always works and rolling back further may not. In that case, restore the
pre-migration backup instead, see below.

Every `rollback` run is logged with who ran it, from which release, and the target version.

#### Restoring the pre-migration backup

Restore it when `rollback` cannot help. Run the pre-migration restore in the backup Dagster UI, choosing the backup
taken at the start of the update, then deploy the previous bundle as in step 2 above. Do not start the newer release
again after the restore: its `migrate` step would apply the same migrations once more. The backup was taken while no
service was running, so restoring it right after the update loses no writes; the longer the newer release has served
users, the more of their writes the restore drops.

#### If `migrate` stops the update

| `migrate` says                                            | What happened                                                      | What to do                                                                                                                                                                    |
| --------------------------------------------------------- | ------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| The database is at a migration this release does not ship | An older release was started against data a newer release migrated | Deploy the newer release again, run its `rollback --to-version`, then deploy the older one. There is no override: the older release would apply its migrations a second time. |
| A backup must be confirmed                                | Migrations are pending and `MIGRATION_PRE_BACKUP_ENABLED=false`    | Take your own backup, then run `migrate` once with `MIGRATION_BACKUP_CONFIRMED=true`                                                                                          |
| The pre-migration backup failed                           | The update stopped before migrating, so the data is unchanged      | Fix the cause (often disk space in the backup bucket) and run the update again                                                                                                |
| A migration failed                                        | The update stopped before any service started                      | Fix the cause and run the update again: migrations are written to be re-run. Do **not** run `rollback`, which would undo the previous, healthy migration instead.             |

A full restore with `full_restore_job` returns every service to the moment of a daily backup and drops every write made
since. It is not needed to undo a data migration: the pre-migration backup covers the only data a migration changes.

______________________________________________________________________

## Compatibility

Customer code pins to specific core versions to maintain stability. A compatibility matrix tracks which customer
versions work with which core versions:

| Customer Version | Core Version | Status    | Notes              |
| ---------------- | ------------ | --------- | ------------------ |
| v1.0.0           | v0.1.2       | Legacy    | End of life        |
| v1.1.0           | v1.2.3       | Supported | Current production |
| v1.2.0           | v1.2.3       | Supported | Latest features    |
| v2.0.0           | v2.3.4       | Testing   | Next major release |

Staging environments should match production infrastructure and use representative datasets for testing compatibility
before production updates.

______________________________________________________________________

## Monitoring

The observability stack includes Langfuse for AI-specific tracing, OpenTelemetry for distributed tracing, and optional
SigNoz Cloud for external metrics and logs. Monitor core services (API, Web, Dagster) and customer services (agents,
pipelines, processes) during and after updates.

______________________________________________________________________

## Continuous Postgres maintenance

The platform includes automated database maintenance that operators do not need to schedule manually. Two jobs run in
the same Dagster instance as backup (UI at `http://localhost:3004`) and keep the `dagster` database bounded over time:
weekly `dagster_cleanup_job` prunes verbose log entries and transient framework events from `event_logs`, and monthly
`postgres_repack_job` reclaims disk pages via `pg_repack`. Both are mutually exclusive with backup via Dagster's
run-coordinator tag concurrency.

This is what keeps a 5-year-old deployment's Postgres footprint comparable to a 3-month-old one. See
[Backup and Recovery](../4_backup_and_recovery/#continuous-postgres-maintenance) for retention windows and the
`MAINTENANCE_DISABLED` kill switch.

______________________________________________________________________

## Related documentation

- [Deployment Options](../1_deployment_options/) - Per-instance architecture
- [Multi-tenancy](../../16_multi_tenancy/) - Logical separation within instances
- [Backup and Recovery](../4_backup_and_recovery/) - Backup strategies
- [Core Components](../../../1_vision_and_positioning/3_core_components/) - Component dependencies
