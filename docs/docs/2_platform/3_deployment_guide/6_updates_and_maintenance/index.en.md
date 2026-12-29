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

### Data Extraction profile instructions

The release that adds the **Instruction** section to Data Extraction profiles drops their old **Instructions** field.
Text stored there is no longer read: every profile with the section on uses the section's **Instruction Prompt**, which
starts from a default, and a profile with the section off has no instructions of its own. Profiles that relied on the
old field answer without it until an admin sets them up again. After the update, open each Data Extraction profile in
the Admin UI, pick its **Document Type**, and write what the old instructions said into the **Instruction Prompt**.

### LiteLLM 1.108.33

The release that moves LiteLLM from 1.106.4 to 1.108.33 closes the security advisories GHSA-pr9m-xfj5-j534,
GHSA-6g5v-v6mm-qqfv and GHSA-mr5r-2ffj-28wp. It pulls `ghcr.io/bbvch-ai/aihub-core/litellm:v1.108.33`, which the
maintainers publish to the registry before the release, so there is nothing to prepare for the image itself.

LiteLLM changes its database on first start. Back it up before `docker compose up -d`:

```bash
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -Fc litellm' > litellm-before-1.108.33.dump
```

The nine migrations run on their own. They only add tables and columns and leave the spend log alone, so its size does
not matter: on a 2.5 GB copy of a database they took less than a second. After startup, LiteLLM builds one new index in
the background. Never run two LiteLLM versions against the same database at once. To roll back, start the previous
release's tag, `v1.106.4`: it logs a warning that the database has migrations it does not know, and starts as before.
Rolling back brings the advisories back.

After the update:

- The embedding cache starts empty and now keeps its entries per LiteLLM key. Ingestion embeds with one key for all
  tenants, and OpenWebUI's own document search uses one key too, so both still share entries. Knowledge search by agents
  and through the API embeds with each user's own key, so only that user's repeated queries hit the cache. Expect more
  calls to the embedding provider than before.
- `enforce_fallback_model_access` is now on by default: LiteLLM skips a configured fallback when the calling key could
  not call the fallback model directly, and the caller gets the primary model's error. Keys the Hub creates have no
  model restriction and are not affected. A key made by hand with a restricted model list may lose its fallbacks.
- LiteLLM logs `trusted_proxy_ranges is not set` at startup. The warning is expected. Until the platform sets it,
  LiteLLM counts failed sign-ins to its UI by the address of the proxy in front of it rather than by the user's; setting
  it is follow-up work.

#### Look for a takeover

On 1.106.4, a crafted request could make LiteLLM create an admin user with a key, and an admin can add a guardrail that
runs code inside the LiteLLM container (GHSA-w3rf-r5cc-8jcg), or a model or MCP server that points to another host. The
update removes none of this. Check every deployment, and first those that ran a release before 0.326.0, where LiteLLM
could be reached from the internet. List what could be one:

```bash
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d litellm' <<'SQL'
SELECT user_id, user_role, created_at FROM "LiteLLM_UserTable"
  WHERE user_role IS DISTINCT FROM 'internal_user_viewer' ORDER BY created_at;
SELECT t.token, t.key_alias, t.user_id, u.user_role, t.team_id, t.created_at
  FROM "LiteLLM_VerificationToken" t LEFT JOIN "LiteLLM_UserTable" u ON u.user_id = t.user_id
  WHERE u.user_role IS DISTINCT FROM 'internal_user_viewer'
    OR t.key_alias IS NULL OR t.key_alias NOT LIKE '%- Auto Generated Key%'
  ORDER BY t.created_at;
SELECT guardrail_id, guardrail_name, litellm_params->>'guardrail' AS type, created_at FROM "LiteLLM_GuardrailsTable";
SELECT param_name FROM "LiteLLM_Config";
SELECT rolname, rolsuper, rolcreaterole FROM pg_roles WHERE rolsuper OR rolcreaterole;
SELECT string_agg(format('SELECT %L AS "table", count(*) FROM %I HAVING count(*) > 0', tablename, tablename), ' UNION ALL ')
  FROM pg_tables WHERE schemaname = 'public' AND tablename IN ('LiteLLM_MCPServerTable', 'LiteLLM_ProxyModelTable',
    'LiteLLM_CredentialsTable', 'LiteLLM_SearchToolsTable', 'LiteLLM_ConfigOverrides', 'LiteLLM_SSOConfig',
    'LiteLLM_CacheConfig', 'LiteLLM_AgentsTable', 'LiteLLM_PolicyTable', 'LiteLLM_PolicyAttachmentTable',
    'LiteLLM_PromptTable', 'LiteLLM_ManagedVectorStoresTable', 'LiteLLM_JWTKeyMapping', 'LiteLLM_InvitationLink') \gexec
SQL
```

What is normal:

- **Users**: only `default_user_id` (`proxy_admin`), which LiteLLM creates at the first sign-in to its UI. The Hub's
  users are left out.
- **Keys**: only the UI's sign-in keys: user `default_user_id`, team `litellm-dashboard`, valid for a day. The keys the
  Hub makes for its users are left out.
- **Guardrails**: none. The Hub's `pii-anonymisation` guardrail comes from the configuration file, not from this table.
- **`LiteLLM_Config`**: `auto_router_tuning_baseline_v3` and `mcp_catalog`, which LiteLLM writes itself, and settings
  you saved in its UI. Read any other row: `general_settings` can hold a route to another host.
- **Postgres roles**: only your `POSTGRES_USER`. Another one keeps its access after you change `POSTGRES_PASSWORD`.
- **The last list**, of other configuration tables that are not empty: only what you added in the LiteLLM UI, such as
  models and credentials. Look at the rows of every table it names.
- Anything you created by hand.

If you find something nobody recognises, assume LiteLLM was taken over: treat the deployment as compromised, and rotate
every secret below. A clean result is no proof, because an attacker with that access could also have hidden or removed
the rows, so rotate the secrets either way. Remove what you found from inside the LiteLLM container, with its master
key, then run the query again:

```bash
litellm_api() {
  docker compose exec -T litellm python3 -c 'import os, sys, urllib.request as u; print(u.urlopen(u.Request("http://localhost:4000" + sys.argv[1], data=sys.argv[2].encode() or None, method=sys.argv[3], headers={"Authorization": "Bearer " + os.environ["LITELLM_MASTER_KEY"], "Content-Type": "application/json"})).read().decode())' "$@"
}
litellm_api /user/delete '{"user_ids": ["<user_id>"]}' POST     # deletes the user's keys too
litellm_api /key/delete '{"keys": ["<token>"]}' POST            # a key whose user is not deleted
litellm_api /guardrails/<guardrail_id> '' DELETE
```

For anything else, delete the row with `psql` and run `docker compose restart litellm`.

#### Rotate secrets

On 1.106.4, any valid LiteLLM key could make LiteLLM send a provider key to another host, or read the proxy's
environment, which holds the master key, the database URL and the other secrets below. Put new values in `.env` for:

- the provider keys (`SWISS_LLM_CLOUD_*_API_KEY`, `STONEY_CLOUD_API_KEY`, `GEMINI_API_KEY`, `HUGGINGFACE_API_KEY`,
  `LOCAL_LLM_TOKEN`), and rotate any provider key entered in the LiteLLM UI at the provider;
- `LITELLM_UI_PASSWORD`, `REDIS_TOKEN` and `PRESIDIO_ANALYZER_API_KEY`;
- `POSTGRES_PASSWORD`. Postgres keeps the password its data directory was created with, so also set the new one in the
  database before restarting, or no service can connect:

```bash
(
set -a; . ./.env; set +a
docker compose exec -T -e NEW_POSTGRES_PASSWORD="$POSTGRES_PASSWORD" postgres sh -c 'psql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 -v user="$POSTGRES_USER" -v pw="$NEW_POSTGRES_PASSWORD"' <<'SQL'
ALTER ROLE :"user" PASSWORD :'pw';
SQL
)
```

Then run `docker compose up -d`. The other services use the same Postgres and Valkey secrets and pick up the new values
on the same restart.

Once the models work with the new provider keys, revoke the old ones at the provider. Until then, a leaked key still
works. Check first that no other deployment uses the same key.

::: warning
The master key may already be exposed, but do not rotate `LITELLM_MASTER_KEY` until
[aihub-core#2753](https://github.com/bbvch-ai/aihub-core/issues/2753) ships. Until then, whoever has it keeps full
access to LiteLLM from inside the Docker network, so treat waiting as a temporary risk and rotate the key as soon as
that release is out. LiteLLM encrypts what it stores in its database with `LITELLM_SALT_KEY`, or with the master key
when that is not set, and the platform does not pass `LITELLM_SALT_KEY` to the container yet. A new master key alone
would leave those values unreadable. Once a release with that fix is installed:

1. Set `LITELLM_SALT_KEY` to the **old** master key.
2. Set the new `LITELLM_MASTER_KEY` and run `docker compose up -d`.
3. Block the users' old LiteLLM keys. A new master key gives every user a new key, and the old keys stay valid until
   they are blocked. Block rather than delete them, as ADR `2026_11_17_litellm_user_keys_derived_from_the_master_key`
   says: the Hub finds a blocked key and does not create it again. The cost is that agents on a release from before key
   generations stop working until they are upgraded.
   - The Hub names a user's key `<name> (<user id>) - Auto Generated Key <generation>`; keys from before key generations
     end in `- Auto Generated Key` alone. The new generation is the same for every user, so one new key shows it: once
     any user has called a model after the restart, open their new key on the **Virtual Keys** page of the LiteLLM UI
     and note the generation at the end of its alias (its metadata holds it as `swiss_ai_hub_key_generation`).
   - With the master key,
     `GET /key/list?key_alias=Auto%20Generated%20Key&substring_matching=true&return_full_object=true&size=100` lists the
     keys one page at a time (`&page=2` and so on). Block each key whose alias ends in `Auto Generated Key`, with or
     without a generation, except those of the new generation, with `POST /key/block` and `{"key": "<token>"}`, using
     the `token` the list returns. The list also matches other keys whose alias merely contains these words, so check
     each alias first.
   - List the keys again afterwards: each blocked key shows `"blocked": true`.
:::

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
