# deployment - Docker Compose Infrastructure-as-Code

**Purpose**: Jinja2 template system that generates all Docker Compose files and service configurations. A single
template (`docker-compose.yml.j2`) + a single config file (`compose-config.yml`) produce 10 docker-compose variants (5
stages x 2 GPU modes) plus ~80 service config files. **NEVER edit generated files directly** — edit the templates and
run `make generate-compose`.

## Folder Structure

```
deployment/
├── compose-config.yml                  # Image tags + stage-specific values (SINGLE SOURCE OF TRUTH)
├── generate_compose.py                 # Jinja2 renderer (5 stages × 2 GPU modes)
├── Makefile                            # Image mirroring utilities only (not generation)
├── templates/
│   ├── docker-compose.yml.j2          # Main compose template (~3000 lines)
│   └── configs/                       # Service config templates
│       ├── nats-config.conf.j2        # NATS server config (auth, limits, JetStream)
│       ├── litellm-config.yml.j2      # LLM router (models, guardrails, fallbacks)
│       ├── dagster-config.yml.j2      # Dagster orchestrator (DB, concurrency, timeouts)
│       ├── workspace.yml.j2           # Dagster workspace (pipeline gRPC servers)
│       ├── otel-config.yml.j2         # OTEL Collector (receivers, exporters, filtering)
│       ├── traefik-config.yml.j2      # Traefik static config (entrypoints, providers, ACME)
│       ├── traefik-middlewares.yml.j2  # Security headers middleware
│       ├── traefik-tls.yml.j2         # Self-signed cert config (local/build only)
│       ├── milvus-config.yml.j2       # Milvus vector DB config
│       ├── clickhouse-backup.xml.j2   # ClickHouse S3 named disk for BACKUP TO Disk()
│       ├── backup-dagster.yml.j2      # Backup Dagster instance config (SQLite, logging)
│       ├── backup-workspace.yml.j2    # Backup Dagster workspace (gRPC code server)
│       ├── init.Dockerfile.j2         # etcd init container
│       ├── init_etcd.sh.j2            # etcd auth setup (idempotent)
│       ├── s3-entrypoint.sh.j2        # SeaweedFS S3 gateway startup
│       ├── s3-init-buckets.sh.j2      # S3 bucket creation + CORS
│       ├── s3-ttl-init.sh.j2          # Bucket expiry as filer TTL rules (never S3 lifecycle, see ADR 2026_10_27)
│       ├── sandbox-mirror.sh.j2       # Sandbox mirror loop: one sync per home, size cap, removed homes
│       ├── pg-init-multiple-dbs.sh.j2 # PostgreSQL multi-database init
│       ├── openwebui-init-openwebui.sh.j2  # OpenWebUI init (functions + service account + default language + Code Interpreter prompt)
│       ├── openwebui-code-interpreter-prompt.txt  # Replaces OpenWebUI's Code Interpreter prompt (no /mnt/uploads links)
│       ├── ferretdb-init.sh.j2        # FerretDB PG init (read-only role of the knowledge content search)
│       └── keycloak/                  # Realm config (standalone JSON templates, see Keycloak section)
│           ├── bootstrap/             # First-start-only seeds: realm-settings, components, groups, users-superuser,
│           │                          #   identity-providers
│           └── managed/               # Reconciled every start by keycloak-config-cli: 10-roles, 20-client-scopes,
│                                      #   30-clients, 40-auth-flows, 60-service-accounts
└── templates/openwebui_functions/      # OpenWebUI Python functions (copied to configs/)
    ├── aihub_pipeline.py               # Agent connector pipe (relays title/follow-ups, tags conversations)
    ├── aihub_feature_filter.py         # Inlet filter (agent models only): chat toggles → requested features for the pipe
    ├── aihub_title_filter.py           # Outlet filter (agent models only): restores agent title after OpenWebUI's first-turn fallback
    ├── aihub_language_filter.py        # Inlet filter (AI Hub's plain models only): adds the user's language to the request body
    ├── openai_pipeline.py
    ├── memory_action.py
    ├── source_action.py
    └── tracing_action.py
```

**Generated outputs** (under `infra/` — NEVER edit directly):

- `infra/docker-compose.{stage}{.gpu}.yml` — 10 compose files
- `infra/configs/{service}/{config}.{stage}{.gpu}.{ext}` — ~80 stage-variant config files
- `infra/configs/litellm/litellm-config.{variant}.{stage}{.gpu}.yml` — 20 files, see "LiteLLM provider variants"
- `infra/configs/{service}/{static-scripts}` — ~8 stage-independent scripts (etcd, seaweedfs, postgres, openwebui,
  ferretdb, sandbox-mirror)

### LiteLLM provider variants

The LiteLLM config carries a **third axis** on top of stage x hardware: `LITELLM_VARIANTS` in `generate_compose.py`
(`infomaniak`, `stoney`). Any spec whose name pattern contains `{variant}` is rendered once per entry; everything else
keeps the two-axis shape.

Both files ship in every compose variant and in every release bundle, mounted side by side. The deployment chooses one
at `docker compose up` via **`LITELLM_CONFIG_VARIANT`**, which compose interpolates into the litellm `command:`. Only
the default chat model (`text-generation/gemma-4-31B-it`) differs between them — stoney-cloud with a 155648-token input
limit on `stoney`, Infomaniak with 91824 on `infomaniak`. Every other model is identical. A variant exists only because
one model is served by both providers with different limits; it is not the way to hide a model.

GLM 5.3 Flash and DeepSeek V4.1 Flash are served only by stoney-cloud, so both files list them with
`STONEY_CLOUD_API_*`: one config can mix providers, each entry carries its own `api_base` and `api_key`. Who sees an
unverified model is decided by access rules, not by the config: a tenant created since v0.321.0 gets a ceiling that
lists models one by one, so a model added later stays hidden until a sysadmin grants it. Check the ceilings of tenants
with a broad one (`aihub.admin.>`, `aihub.user.>`, `aihub.user.model.text-generation.>`) before such a model ships.

**`max_input_tokens` is the provider's window minus `max_output_tokens`.** Both providers count input and output against
one window, and every agent call requests the full `max_output_tokens`, so agents fitting prompts to the provider's
whole window get a "maximum context length" 400 on every long conversation (issue #2077). The window is the number in
that 400, not what a provider's model catalogue declares as its input limit: Infomaniak lists 100000 for gemma (window
100016\) and for Ministral (window 80000). To measure it, send one prompt twice, with `max_tokens=1` and with
`max_output_tokens`; the second one's 400 names the window.

This is deliberately **not** a stage or channel conditional. Every release bundle renders as `stage='latest'`
(`generate_release`), and all customers deploy the same `latest` artifact, so which provider serves a model is a
per-deployment property — not something the build can decide. It also makes switching or rolling back an env change plus
a `litellm` restart rather than a rebuild. An unset or misspelled value points `--config` at a file that does not exist,
so LiteLLM fails to start loudly instead of silently falling back.

`max_input_tokens` and the cost fields must stay **literal numbers** in the template. LiteLLM does resolve `os.environ/`
inside `model_info`, but the result is a *string* and nothing coerces it — which would break `context_window` arithmetic
and make `ModelInfoDTO` silently drop the field. Only `api_base`/`api_key` are safe to drive from env.

The spend-log settings are the deliberate env-driven `general_settings`: `store_prompts_in_spend_logs` and
`maximum_spend_logs_retention_period` read `LITELLM_STORE_PROMPTS_IN_SPEND_LOGS` and
`LITELLM_SPEND_LOG_RETENTION_PERIOD`, which compose builds as `"${LITELLM_SPEND_LOG_RETENTION_DAYS}d"` because LiteLLM
takes a bare number for invalid. Keep both keys declared in the template: LiteLLM lets the file own every key it
declares, so its UI and database cannot override them. The cleanup runs on `maximum_spend_logs_cleanup_cron`, never
`maximum_spend_logs_retention_interval`, which counts from each restart and so never ran. `_validate_spend_log_settings`
in `generate_compose.py` enforces all of it. ADR
`docs/arc42/decisions/2026_12_01_litellm_spend_logs_keep_no_prompt_text.md`.

`default_temperature`, `default_top_p` and `max_images` are AI-Hub keys curated by hand per chat model, under the same
literal-number rule.

- **`default_temperature` and `default_top_p`** are what an agent samples at when its profile leaves the field unset
  (`LLMConfig.resolved_temperature` / `resolved_top_p`). Take them from the model's `generation_config.json` on Hugging
  Face, or from its model card when that file sets none. A model without `default_temperature` is sampled at 0.0;
  without `default_top_p`, the provider decides.
- **`max_images`** is the most images one request may carry, so `ImageAdmission` refuses or trims before the provider
  rejects the call. Set it only where the limit is known: for the local Qwen3-VL it must match vLLM's
  `--limit-mm-per-prompt` in the compose template.

`aihub_hosting_location` (`local`, `swiss_cloud`, `eu`, `global`) is required on **every** model. The
`pii-anonymisation` guardrail (`templates/litellm_functions/pii_anonymisation_guardrail.py`, mounted into litellm like
`custom_callbacks.py`) anonymises a chat call through the Presidio analyzer and restores the answer, streamed or not,
when the call sends `"guardrails": ["pii-anonymisation"]` (profiles with the checkbox do), and, only where
`PII_ANONYMISE_EXTERNAL_MODELS=true` (off in `.env.dev` and `.env.prod`), on every call to a model that is not `local`.
Any other value of the switch counts as `true`: never make the guardrail's constructor raise, because LiteLLM v1.106.2
then starts without the guardrail and drops the requested anonymisation too. The guardrail treats a model without the
key as external; `generate_compose.py` rejects a missing or unknown location anyway, so a typo cannot silently anonymise
a local model. Each handled call also leaves a `pii-anonymisation` span for Langfuse (`pii_anonymisation_audit.py`,
mounted next to the guardrail, sent to `OTEL_EXPORTER_OTLP_ENDPOINT`). Tests:
`uv run --with "litellm==1.108.33" --with opentelemetry-exporter-otlp-proto-grpc pytest infra/deployment/templates/litellm_functions/`
(unit) and `uv run pytest infra/deployment/tests/pii_guardrail/` (live, through a real proxy and analyzer). Re-run both
on a LiteLLM upgrade: the guardrail relies on its custom-guardrail interface. LiteLLM follows its plain release tags (no
more `-stable` tags after `v1.83.14-stable`); the upgrade checks and the rollback path are in ADR
`docs/arc42/decisions/2026_10_22_litellm_follows_plain_release_tags.md`. See ADR
`docs/arc42/decisions/2026_10_21_presidio_streaming_guardrail_for_pii_anonymisation.md`.

A LiteLLM upgrade also re-runs
`uv run pytest -m integration swiss_ai_hub/core/infrastructure/litellm/tests/integration/test_user_key_provisioning.py`
in `packages/core`: the Hub finds a user's key through `/v2/key/info`, which is outside LiteLLM's published schema. If
that stops finding keys, every user's first request after a restart fails. See ADR
`docs/arc42/decisions/2026_11_17_litellm_user_keys_derived_from_the_master_key.md`.

It also re-checks the spend log on a one-off proxy (`docker compose run --rm --no-deps -p 4099:4000 litellm`, so the
shared `litellm` container is not recreated): `/config/list?config_type=general_settings` shows both spend-log settings
resolved from env and not stored in the database, the log shows `Spend log cleanup scheduled with cron: 0 2 * * *` (with
`LITELLM_LOG=INFO`), a chat call's `LiteLLM_SpendLogs` row has `{}` for `proxy_server_request`, `response` and
`messages` while its cost and the customer's daily totals rise, and a probe row older than the retention disappears at
the next cleanup run (use a config copy whose cron is `* * * * *`, and a retention longer than the oldest dev row).
`maximum_spend_logs_cleanup_cron` is not among LiteLLM's typed settings, so a rename upstream would drop the cleanup
without an error.

`tenant_attribution.py` (also mounted next to `custom_callbacks.py` and listed under `callbacks`) books every call that
names no LiteLLM customer to `no-tenant`. The Hub names the acting tenant as the customer on the calls it makes for a
user, and this hook catches the rest (pipelines, MinerU, the memory writer), so the customers add up to the instance
total in LiteLLM's Customer Usage view. ADR `docs/arc42/decisions/2026_11_09_acting_tenant_as_litellm_customer.md`.

Model pickers read three more curated keys from `/v1/model/info`:

- **`aihub_display_name`** is the name a picker shows instead of the LiteLLM id. Set it on every model; it is not
  validated, and the API falls back to the id without its prefix.
- **`aihub_general_purpose`** is `false` only for a model built for one job (today MinerU, an OCR model).
  `/models/mode/{mode}` and every model picker leave such a model out, and neither an agent or process profile nor a
  knowledge database can be saved with it. It is ours rather than a LiteLLM `mode` on purpose: `mode` decides how
  LiteLLM calls and health-probes a model, and MinerU is served over `/chat/completions`. A model without the key counts
  as general-purpose, which covers models an operator adds through the LiteLLM UI.
- **`supports_reasoning`** says whether the model can produce a thinking phase at all, not whether it does by default
  (gemma only thinks when asked). LiteLLM forwards `reasoning_effort` to every model it does not know, whatever this
  flag says, so a provider that rejects it needs `reasoning_effort` in `additional_drop_params` (Ministral does).

`generate_compose.py` requires `supports_function_calling`, `supports_response_schema`, `supports_vision`,
`supports_reasoning` and `aihub_general_purpose` as explicit `true`/`false` on every `mode: chat` model
(`CHAT_FLAG_KEYS`): a picker that requires a capability treats a flag LiteLLM reports as `null` as unsupported. Keep
`HOSTING_LOCATIONS` in sync with `HostingLocation` in `packages/core`, which pickers filter on.

`aihub_openwebui_function_calling` (`native` or `legacy`, default `legacy`) is an AI-Hub key in a chat model's
`model_info`. `OpenWebuiProvisioner` reads it from `/v1/model/info` and enforces it as that model's OpenWebUI Function
Calling mode on every API start, reverting manual admin-panel edits. Only Kimi-K2.6 sets `native`, for Open Terminal's
multi-tool orchestration.

At runtime, an unknown value aborts that API start's **whole** OpenWebUI provisioning run, not just that model's sync.
No LLM model is created, renamed or updated, so a model newly added to LiteLLM never appears. Access grants are not
refreshed either, until the next agent sync. The only sign is one logged exception, because startup provisioning is
non-fatal. To keep that from reaching a VM, `generate_compose.py` rejects any value other than `native` or `legacy`, so
`make generate-compose`, and with it CI's Env / Compose Consistency job, fails on a typo. Keep its
`OPENWEBUI_FUNCTION_CALLING_MODES` in sync with `AvailableModel.function_calling` in `packages/core`.

## Generation Pipeline

```
make generate-compose  →  uv run python deployment/generate_compose.py
```

1. Loads `compose-config.yml` as Jinja2 context
2. Renders each template across 5 stages x 2 GPU modes = 10 variants
3. Writes compose files to repo root, config files to `configs/` subdirs
4. Copies OpenWebUI Python functions from templates to `configs/openwebui/functions/`

**After ANY change to templates or `compose-config.yml`**: run `make generate-compose` and commit BOTH the template
changes AND the regenerated output files.

Note that `make generate-compose` also runs `make format-yaml`, which is repo-wide: if any YAML outside `infra/` is not
yamlfix-clean on `main`, it gets reformatted into your working tree. Revert that churn before committing so the diff
stays reviewable.

### Global and per-model OpenWebUI functions

`init-openwebui.sh` registers every function as global unless its frontmatter says `global: false`, and deletes the ids
listed in `RETIRED_FUNCTION_IDS` so a function removed from the repo stops running. A non-global filter runs only on the
models listing it in `meta.filterIds`, which is how the OpenWebUI provisioner attaches our agent filters
(`AGENT_FILTER_IDS` in `openwebui_provisioner.py`) to agent models and keeps them off plain LLM chats.

### Applying an OpenWebUI function change to a running stack

`configs/openwebui/functions/*.py` is **not** what OpenWebUI executes. The one-shot `openwebui-init` container reads
those files and upserts each one into the `function` table of the `openwebui` PostgreSQL database (`init-openwebui.sh`,
`ON CONFLICT DO UPDATE`); OpenWebUI runs the row, and `open-webui` does not even mount the functions directory. So
editing a function — or regenerating it — changes nothing about the running pipe, and neither does restarting
`open-webui` on its own, because the stale content is in the database. Re-register, then reload:

```bash
cd infra && docker compose -f docker-compose.dev.yml --env-file ../.env up openwebui-init
docker restart open-webui   # re-imports the function module
```

Verify what is actually live rather than trusting the file:

```bash
docker exec postgres psql -U admin -d openwebui \
  -tAc "select id, updated_at, length(content) from function where id='aihub-pipeline';"
```

## The Stage x Hardware Matrix

| Stage     | Traefik | SSL                | Domain               | 1st-party services | Local inference | Use case                 |
| --------- | ------- | ------------------ | -------------------- | ------------------ | --------------- | ------------------------ |
| `dev`     | None    | None               | localhost            | Not in compose     | CPU models      | Development (infra only) |
| `local`   | Yes     | mkcert self-signed | `*.127.0.0.1.nip.io` | `latest` tag       | None            | Local full-stack testing |
| `build`   | Yes     | mkcert self-signed | `*.127.0.0.1.nip.io` | Built from source  | None            | Source development       |
| `nightly` | Yes     | Let's Encrypt      | `*.${DOMAIN}`        | `nightly` tag      | None\*          | Pre-production           |
| `latest`  | Yes     | Let's Encrypt      | `*.${DOMAIN}`        | `latest` tag       | None\*          | Production               |

Each stage has a `.gpu` variant (e.g., `docker-compose.dev.gpu.yml`) adding NVIDIA GPU support for vLLM and speaches.

\*The current `nightly` and `latest` deployments run the **CPU** compose variants — all inference (chat, embeddings,
transcription) routes to Swiss LLM Cloud endpoints. The `.gpu` variants exist for GPU-capable installs.

## compose-config.yml — The Single Source of Truth

This file drives everything: template rendering, CI/CD service discovery, and image promotion.

- `global.registry_prefix` — container registry path (`ghcr.io/bbvch-ai/aihub-core/`)
- `global.volume_root` — bind mount base (`${VOLUME_ROOT:-./.docker-volumes}`)
- `image_tags` — **flat string** for infrastructure (same across all stages), **dict** for custom services (per-stage):

```yaml
# Infrastructure (flat string — always included):
nats: nats:2.14.10

# Custom service (dict — per-stage tags):
api:
  build: localbuild     # 'localbuild' triggers build: directive instead of image:
  local: api:latest
  nightly: api:nightly
  latest: api:latest
# No 'dev' key → api is excluded from docker-compose.dev.yml

# Postgres is project-managed but published out-of-band: the Dockerfile at
# infra/deployment/docker/postgres/Dockerfile extends pgvector/pgvector:pg17
# with postgresql-17-repack (required by the maintenance subsystem in
# packages/backup). All stages pull the same pinned tag from ghcr; re-publish
# via `make -C infra/deployment build-and-push-postgres-image` after editing
# the Dockerfile.
postgres: pgvector-repack:pg17
```

### Publishing the postgres image

The postgres image is project-managed. Unlike upstream-mirrored images (`make mirror-image`), it's built from our own
Dockerfile and published manually via `make -C infra/deployment build-and-push-postgres-image` (requires
`docker login ghcr.io`). Re-publish whenever:

- The base pgvector tag in `docker/postgres/Dockerfile` changes (Postgres major bump, e.g. `pg17` → `pg18`)
- The `postgresql-17-repack` package needs upgrading (security or bugfix)

After publishing, non-build stages pick up the new image automatically via `docker compose pull`. The `build` stage
continues to build locally so developers test Dockerfile edits without round-tripping through the registry.

### env-guard: placeholder secrets refuse to start

`generate_compose.py` collects every `.env.prod` variable whose value is a placeholder `setup-env.sh` generates (or
`REPLACE_WITH_YOUR_DOMAIN`, see `ENV_GUARD_PLACEHOLDERS`) and renders them into the one-shot `env-guard` service. It
exits 1 and names the variables if any still holds `REPLACE_WITH_`, and `traefik` and `keycloak` depend on it completing
successfully, so `docker compose up` fails instead of serving with default secrets. Optional integrations (Teams,
SharePoint, Azure, provider keys) keep their placeholders and are not checked. A new generated secret in `.env.prod` is
picked up on the next `make generate-compose`.

### Publishing the open-terminal image

The open-terminal image is project-managed. It extends `ghcr.io/open-webui/open-terminal:0.11.34` with additional Python
libraries (reportlab, fpdf2 — the base already ships pandas/openpyxl/xlsxwriter/python-docx/python-pptx/weasyprint/
pypdf/matplotlib/Pillow/numpy/scipy/lxml/PyYAML plus the ffmpeg and pandoc binaries) and headless LibreOffice with
`python3-uno` (Calc/Impress/Writer, for pivot tables, recalculation and rendering decks), TeX Live for offline LaTeX and
`pandoc` PDFs, and poppler-utils for rendering PDF pages to PNG, and is published manually via
`make -C infra/deployment build-and-push-open-terminal-image` (requires `docker login ghcr.io`). Re-publish whenever:

- The upstream `open-terminal` base tag in `docker/open-terminal/Dockerfile` needs bumping
- A new Python library dependency must be baked into the image

The baked-in inventory decides which file formats the sandbox can produce for end users, so re-verify the format matrix
in `docs/docs/2_platform/10_chat_ui/13_file_generation/index.en.md` whenever the base tag moves.

The image also replaces upstream's entrypoint with `provision_existing_homes.sh`, which recreates the account of every
home on the volume before the server starts and then runs upstream's `/app/entrypoint.sh`. Upstream keeps accounts only
in the container and hands out uids in request order, so without it a recreated sandbox could give one user the uid
owning another user's home. Re-check the script against upstream's entrypoint and `user_isolation.py` whenever the base
tag moves, and keep the Dockerfile's `CMD` equal to upstream's (`docker inspect` the base image): setting `ENTRYPOINT`
drops the inherited one. Tests: `test_provision_existing_homes.py` (needs Docker, see its docstring).

After publishing, all stages pull the new image automatically via `docker compose pull`. See ADR:
`docs/arc42/decisions/2026_06_22_openwebui_code_execution_open_terminal.md`.

> **Deployment checklist:** Publish `open-terminal-office:0.11.34-6` to ghcr **before any non-dev stage pulls it**.
> Non-dev stages (`local`/`build` build locally, but `nightly`/`latest` pull from the registry) reference this exact
> tag; if it is not yet published, `open-webui` fails its `depends_on: open-terminal (service_healthy)` gate and the
> stack will not come up. Run `make -C infra/deployment build-and-push-open-terminal-image` first.

### Publishing the Presidio analyzer image

The Presidio analyzer image is project-managed: Presidio 2.2.364 with GLiNER's multilingual PII model
(`urchade/gliner_multi_pii-v1`, pinned revision) and spaCy's `de_core_news_lg` baked in, the hub offline at run time,
and Presidio's stock REST server with three changes: every route but `/health` needs
`Authorization: Bearer <PRESIDIO_ANALYZER_API_KEY>`; GLiNER reads long texts in chunks that start at a word
(`word_aligned_text_chunker.py`; Presidio's own chunker starts inside words, and GLiNER tags the tails as names); and
the chunks of one text go to GLiNER `GLINER_BATCH_SIZE` at a time (`batched_gliner_recognizer.py`, image default 8)
instead of one model call per chunk. Batching keeps Presidio's chunks, offsets and deduplication, so the spans are the
stock recognizer's; padding moves scores by at most about 1e-5. On a 4-CPU laptop it made a 20,000-character text 28%
faster (29 s to 21 s) at the same peak memory; 16 was no faster than 8. The recognizer config
(`templates/configs/presidio-analyzer.yaml`, copied to `infra/configs/presidio/analyzer.yaml`) is mounted, not baked in,
so pattern changes need only `make generate-compose` and a container restart. Every text is analysed under the language
code `de`; see the config header.

Publish with the "Build Presidio analyzer image" workflow (`workflow_dispatch`, `build-presidio-analyzer.yml`) or
`make -C infra/deployment build-and-push-presidio-analyzer-image`. Both build two images from the one Dockerfile and
push the tags pinned in `image_tags.presidio_analyzer` (CPU torch) and `image_tags.presidio_analyzer_gpu` (CUDA torch
via the `TORCH_INDEX` build argument: a 4.8 GB download and 7.8 GB on disk, against 2.0 GB and 3.3 GB). Each deployment
pulls only the image its compose file names, so CPU deployments never download the GPU image. Bump both tags together
with every change to `docker/presidio-analyzer/` and publish **before any stage pulls them**: CI's backend tests start
`litellm`, which depends on the analyzer. The `.gpu` compose variants run the GPU image with an NVIDIA device
reservation; the CPU variants are unchanged. Presidio puts GLiNER on CUDA only when torch sees a GPU, so the GPU image
falls back to the CPU on a host without one. Live acceptance tests: `docker/presidio-analyzer/test_presidio_analyzer.py`
(manual, see its docstring).

Measured on a laptop CPU with the 4-thread limit: a short request takes about 0.2-0.3 s, a 20k-token prompt (a 59K
character mail thread with personal data in every message) 46 s, and the container holds 2.8 GiB after it (limit 4G).
The image is a 2.0 GB download and 3.3 GB on disk. Long prompts are what the gunicorn worker timeout (300 s) and the
guardrail's timeout must allow for.

Capacity is per deployment: `PRESIDIO_ANALYZER_{CPUS,MEMORY,WORKERS,THREADS,TORCH_THREADS}` size the container and
`PRESIDIO_ANALYZER_TIMEOUT_SECONDS` the guardrail's wait. All six are optional, with `${VAR:-default}` in the template
(4 / 4G / 1 / 4 / 2 / 150) and only commented out in `.env.dev` / `.env.prod`, because `make check-env` rejects a
defaulted variable that `.env` defines (see Env Var Conventions). One analysis takes the same time on any host (GLiNER
is 99% of it); more CPUs only serve more calls at once, 4 to 8 CPUs measured 1.8 to 1.9 times the throughput. Keep
workers x threads x torch threads at the CPU limit, about 3 GiB per worker, and torch threads at 2 (1 makes a long text
3 to 4 times slower). The sizing table for operators is in `docs/docs/2_platform/13_language_models/2_anonymization/`.
The guardrail analyses the texts of one call side by side (at most `PARALLEL_ANALYSES_PER_CALL`) and reuses spans of
texts it has seen from an in-memory cache keyed by the text's hash, so a conversation's history is not re-analysed on
every call.

### Publishing the browser-proxy image

The browser-proxy image is project-managed: Alpine 3.23 with `squid=7.6-r0`, our `squid.conf` and emptied error pages,
built from `docker/browser-proxy/` and published with `make -C infra/deployment build-and-push-browser-proxy-image`
(requires `docker login ghcr.io`). Bump the `-N` suffix of `browser-proxy:7.6-1` in the Makefile and
`image_tags.browser_proxy` with every change to that folder. Three settings look optional and are not (each verified
against Playwright 1.63): `CONNECT` is allowed to every `Safe_ports` port, because `route.fetch` tunnels plain `http://`
with `CONNECT` too; the error pages stay empty, or about half the refusals reach the agent as `Route.fetch: aborted`
instead of a 403 with `X-Squid-Error`; and `::ffff:0:0/96` stays out of `not_public`, because Squid stores IPv4 in that
form and the range would refuse all of IPv4.

Check the [Squid advisories](https://github.com/squid-cache/squid/security/advisories) when bumping the base, not an
image scan. Alpine 3.22 froze Squid at 6.12, which upstream no longer fixes, and Alpine's secdb lists only the CVEs
Alpine patched, so Trivy and Grype reported that image clean despite 11 published advisories.

> **Deployment checklist:** publish `browser-proxy:7.6-1` to ghcr **before any non-dev stage pulls it**. Without it the
> pull fails and with it the whole `docker compose up`.

### Publishing the MinerU images

Both MinerU images are project-managed and built from `docker/mineru/`: `mineru-api` (`Dockerfile.api`, MinerU without
local models, CPU only, every stage) and `mineru-vlm` (`Dockerfile.vlm`, vLLM serving `MinerU2.5-Pro-2605-1.2B`, GPU
variants only). Publish both with `make -C infra/deployment build-and-push-mineru-images` (requires
`docker login ghcr.io`); it pushes the tags pinned in `image_tags.mineru_api` and `image_tags.mineru_vlm`, which follow
the MinerU version (`v3.4.5`). Two settings in `Dockerfile.api` are not optional: `--allow-public-http-client` in the
`ENTRYPOINT` (bound to `0.0.0.0`, MinerU 3.x refuses every `vlm-http-client` parse without it, and compose `command:`
and Helm `args:` replace `CMD`), and `MINERU_API_TASK_RETENTION_SECONDS=600` (MinerU keeps every task's output on the
container's disk for 24 hours by default; the parse cache already holds it). `Dockerfile.vlm` downloads the model as the
non-root runtime user, because MinerU finds a baked-in model only through `~/mineru.json`; downloaded as root, the
container stops at start with `'NoneType' object has no attribute 'get'` (the `v2.7.5` image predates the user and ran
as root).

The OCR model differs by hardware: GPU stacks serve the Pro model in `mineru-vlm`, CPU stacks call Swiss LLM Cloud,
which hosts only `MinerU2.5-2509-1.2B`. Three names must agree for each variant: `ocr_model` in `docker-compose.yml.j2`,
`ocr_model_id` in `configs/litellm-config.yml.j2`, and `--served-model-name` in `mineru-vlm`'s command. `mineru-api`
checks its `MINERU_VL_MODEL_NAME` against LiteLLM's `/v1/models` before it parses, so a mismatch fails every document.
Services run outside Docker find no `MINERU_VLM_NAME` in `.env` and fall back to the CPU model's name. Against a GPU dev
stack, set it to `text-generation/MinerU2.5-Pro-2605-1.2B` yourself, or their parse-cache keys name the wrong model.

> **Deployment checklist:** publish both images to ghcr **before any non-dev stage pulls the new tags**. aihub-k8s pins
> `mineruApi` separately (CPU only, no `mineru-vlm`); bump it there after publishing.

### Images rebuilt for a current CA bundle

Upstream images freeze their CA bundles at build time. After the eMudhra intermediate CA compromise (2026-10), releases
built earlier still trust `emSign ECC Root CA - G3`, so three images refresh their bundles in our own Dockerfile:

- `docker/rclone/` (`rclone:1.71.2-1`, `make -C infra/deployment build-and-push-rclone-image`): Alpine
  `ca-certificates`. Drop it for the plain mirror once an upstream rclone release ships a clean bundle.
- `docker/playwright/` (`build-and-push-playwright-image`): Ubuntu `ca-certificates` and `libnss3`. Chromium and Firefox
  compile their own root stores in, which change only with a Playwright release.
- `docker/open-webui/` (`build-and-push-openwebui-image`): Debian `ca-certificates`, `certifi`, and
  `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` pointing gRPC at the system bundle instead of its bundled root list.

Keep these lines when bumping the base tag, and publish the new tag **before** pinning it in `compose-config.yml`.

**CI/CD integration**: GitHub Actions workflows (`build-agents.yml`, `set-latest.yml`) parse `compose-config.yml` at
runtime to dynamically discover which services to build and promote. Adding a new agent here is all you need for CI.

## Service Inclusion Logic

The template conditionally includes services based on stage and GPU mode:

- **Infrastructure** (postgres, milvus, nats, valkey, etcd, etc.) — always included
- **AI inference** (speaches, vLLM) — vLLM only when `gpu_enabled`, speaches in all stages
- **1st-party services** (api, web, agents, bot, dagster, pipelines) — only when `image_tags.{service}[stage]` exists
- **Traefik + docker-socket-proxy** — all stages except `dev`
- **oauth2proxy sidecars** (for Attu, Dagster, SeaweedFS, Backup and LiteLLM) — all stages except `dev`
- **env-guard** — all stages except `dev`; Traefik and Keycloak wait for it to exit 0
- **PgBouncer** — all stages except `dev` (dev connects directly to PostgreSQL)
- **vLLM** — only when `gpu_enabled`

Port exposure: direct localhost ports (`8080:8080`) only in `dev`, `local`, `build`. In `nightly`/`latest`, all traffic
routes through Traefik.

## Network Isolation (8 Zones + Control-Plane Networks)

| Network         | Purpose                           | Internal | ICC | Key Services                                                                 |
| --------------- | --------------------------------- | -------- | --- | ---------------------------------------------------------------------------- |
| `proxy`         | External ingress via Traefik      | No       | Yes | traefik, api, web, open-webui, langfuse-web                                  |
| `backend`       | Application/processing services   | Yes\*    | Yes | litellm, langfuse-\*, mineru-api, vLLM (GPU), otel                           |
| `data`          | Databases, caches, message broker | Yes\*    | Yes | postgres, ferretdb, milvus, valkey, nats, click                              |
| `storage`       | SeaweedFS cluster                 | Yes\*    | Yes | seaweedfs-\*, etcd                                                           |
| `egress`        | Outbound internet only            | No       | No  | browser-proxy, searxng, rclone, structured_pipeline, mail agents, Jira agent |
| `code-sandbox`  | Code-execution sandbox + callers  | Yes\*    | Yes | open-terminal (+ open-webui as caller; agents as a follow-up)                |
| `browser`       | Playwright browser + callers      | Yes\*    | Yes | playwright, browser-proxy (+ open-webui and the web-fetching agents)         |
| `pii-detection` | PII detection + callers           | Yes\*    | Yes | presidio-analyzer (+ litellm, universal_agent, anonymiser_agent)             |

\*Internal in non-dev stages. Dev has all networks non-internal for localhost access.

**Cross-network bridges**: Services needing multiple zones get multiple networks (e.g., `seaweedfs-s3` on
storage+backend, `milvus-standalone` on data+storage, `api` on proxy+backend+data+storage, `open-webui` on
proxy+backend+data+storage+code-sandbox).

**`code-sandbox` rationale**: `open-terminal` runs arbitrary user code, so it lives **alone** in `code-sandbox` (not
`backend`). Docker networks are bidirectional — sharing `backend` would let a sandbox breakout reach every backend
service. Callers (open-webui now, agents later) opt in by adding `code-sandbox` to their own network list; the sandbox
itself never joins another zone, so it can reach only its callers. `internal: true` in non-dev also denies it outbound
internet.

**`browser` rationale**: the same pattern for `playwright`, which loads pages users link, so the browser must not share
`backend`. It sits on `browser` only (internal in non-dev): its one way to the internet is `browser-proxy` (Squid, on
`browser` + `egress`), which resolves each name, refuses every address that is not public, and connects to the address
it checked. That is what stops a page reaching the Docker host, the LAN or cloud metadata, including through DNS
rebinding; the agents' URL guard checks only the URL text, because agents have no outside DNS (ADR
`2026_10_29_browser_reaches_the_internet_only_through_a_filtering_proxy`). Callers (open-webui's web loader; the LLM
wrapping, Web Page Assistant, RAG, Expert RAG and Universal agents) add `browser` to their network list; a new
web-fetching agent must too, or it cannot reach `ws://playwright:3000`, and must get `PLAYWRIGHT_PROXY_URL` or it reads
nothing. Open WebUI needs no proxy: its loader performs every request itself and only renders in the browser. In dev,
agents and open-webui reach Playwright through `localhost:3036`, and dev networks are not internal, so only the `local`
stage proves the isolation.

**`pii-detection` rationale**: `presidio-analyzer` receives the personal data the platform anonymises, so it lives alone
in `pii-detection` and only its callers (litellm, agents) join that network. With its models baked in it needs no
outbound internet, which `internal: true` denies in non-dev stages. In dev it publishes port 5002 for agents running on
the host.

**Control-plane networks**: `docker-api` (traefik + docker-socket-proxy), `dagster-ui` / `backup-ui` (each Dagster
webserver + its oauth2-proxy), `dagster` (pipeline webserver, daemon, pgbouncer, pipeline code servers), `backup`
(backup webserver, daemon, backup-code), `backup-docker` (backup-code + `backup-docker-proxy`). The gRPC code servers
also need `backend`/`data`/`storage`, so they bind gRPC to an alias that only exists on their control-plane network
(`<container>-grpc`, `backup-grpc`) — the workspace files and healthchecks use that alias, never `localhost`. A new
pipeline code server needs the same `entrypoint` override, alias and workspace entry. `backup-code` reaches Docker only
through `backup-docker-proxy` (containers API + POST, no exec/images/volumes); a new Docker call outside
`/containers/...` must be enabled there. Neither socket proxy runs `privileged`; both set `security_opt: label=disable`
instead, which SELinux hosts need to open the socket and other hosts ignore. The webservers' localhost ports bind
`127.0.0.1`, because the UI networks are not internal in `local`/`build` and a bare `3000:3000` would publish the
unauthenticated UI on every interface.

**Special**: `open-webui` uses `network_mode: "host"` in dev (to reach services running locally outside Docker).

See ADR: `docs/arc42/decisions/2025_12_22_docker_network_isolation.md`

## Keycloak Realm Configuration (Operator Notes)

The realm config lives in standalone JSON templates under `templates/configs/keycloak/`, split by lifecycle (see ADR
`2026_06_12_declarative_keycloak_realm_reconciliation`):

- **`bootstrap/`** — applied via `--import-realm` on **first start only**, never reconciled: realm-level settings
  (themes, brute force, token and session lifespans), the user-profile component, the startup tenant group seed, the
  superuser seed, and the **identity providers** (Azure Entra ID + its mappers). Operator changes to these in the admin
  console survive restarts — and updating identity-provider config on an already-initialized deployment requires the
  admin console (or a fresh realm DB), since they do not reconcile automatically.
- **Default migration in `keycloak-entrypoint.sh.j2`** — kcadm writes the token and session lifespans and `smtpServer`
  on every start, but **only while the realm still holds the Keycloak default** (so admin-console overrides survive).
  The realm import leaves `smtpServer` empty, because Keycloak validates the sender on import and a sender from an unset
  variable would fail the first start. Exception: the platform's mail server (on `smtp.office365.com`, signing in as
  `KEYCLOAK_SMTP_MAILBOX`) is platform-managed, and its client id and tenant follow `KEYCLOAK_SMTP_*` on every start;
  any other mail server, also an operator's own Microsoft 365 mailbox, is kept.
- **Federated-user marker in `keycloak-entrypoint.sh.j2`** — identity providers are bootstrap-only, so on every start
  the entrypoint adds the `aihub-federated-user-role` Hardcoded Role mapper to each identity provider lacking it and
  grants `AIHubFederatedUser` to users linked before it existed (see "Federated-user gate" below).
- **`managed/`** — reconciled on **every stack start** by the one-shot `keycloak-config` service
  (adorsys/keycloak-config-cli): realm roles, client scopes, clients, custom auth flows, and the `aihub-api-service`
  service account. **File wins**: admin-console edits to these objects are overwritten, and objects removed from config
  are deleted from running realms. Users, tenant groups, and identity providers are never touched
  (`IMPORT_MANAGED_IDENTITYPROVIDER`/`IMPORT_MANAGED_GROUP` are set to `no-delete` as defense in depth).

Rules when editing:

- All entities of one type MUST stay in their single managed file — keycloak-config-cli processes each file as a
  separate full-managed import, so a second file containing e.g. `clients` would delete the first file's clients. The
  numeric prefixes encode the import order (roles → scopes → clients → flows → service accounts).
- Placeholders use keycloak-config-cli syntax: `$(env:VAR)` inside JSON strings, and the quoted `"$(envjson:VAR)"`
  sentinel for raw JSON injection (superuser roles). The entrypoint's bash envsubst handles the same syntax for the
  first-start import. Never use `${VAR}` — it collides with Keycloak-internal placeholders.
- `generate_compose.py` renders the managed templates 1:1 as keycloak-config-cli inputs AND JSON-merges bootstrap +
  managed into `aihub-realm.{stage}.json` for `--import-realm` (fresh boots come up complete without waiting for the
  reconciler). Run `make generate-compose` after any edit and commit the regenerated files.
- The `keycloak-config-cli` image tag in `compose-config.yml` must be bumped together with the Keycloak image (tag
  scheme `{cli-version}-{keycloak-version}`, mirrored via `make mirror-image`). When upstream has no build for the new
  Keycloak version yet, keep the newest release and check on the dev stack that `keycloak-config` still exits 0 against
  an upgraded realm and a fresh `--import-realm` (Keycloak 26.8.3 currently runs with `6.5.1-26.5.5`).
- Since Keycloak 26.8.2 the Admin REST API refuses tokens without the built-in `kc-admin-api` client scope (401). Every
  client that calls it with its own token needs that scope as a default client scope; `aihub-api-service` has it in
  `managed/30-clients.json.j2`. The scope only exists once Keycloak has started, so `--import-realm` ignores the
  reference on a fresh volume. The entrypoint's post-startup step assigns it on every start, so the API does not depend
  on `keycloak-config` (CI starts `keycloak` alone); the reconciler keeps it assigned too.

**Realm mail** (`keycloak.smtp_server` in `compose-config.yml`): every stage sends from `KEYCLOAK_SMTP_MAILBOX` (default
`noreply.ai-hub@bbv.ch`) through `smtp.office365.com` with an OAuth client-credentials token (`authType: token`); with
empty `KEYCLOAK_SMTP_*` values (the dev default) Keycloak simply sends nothing. Invitations are Keycloak's own
admin-triggered "Credential Reset" mail (no platform API or UI). Such a mail names no application, so Keycloak's
"Account updated" page has no link back; the aihub login theme's `info.ftl` (template `keycloak-theme-info.ftl`) adds
one to `AIHUB_FRONTEND_ORIGIN` (`https://${DOMAIN}` in deployed stages) wherever Keycloak shows none. A Keycloak hosting
several realms (aihub-k8s) sets `aihubUrl.<realm name>` in `theme.properties` per realm; it wins over `aihubUrl`. The
client secret is the one deliberate `${...}` placeholder in the realm: `${vault.smtp-client-secret}` is resolved by
Keycloak's file vault, which the entrypoint fills from `KEYCLOAK_SMTP_CLIENT_SECRET` into a tmpfs at
`/opt/keycloak/vault`. Operator setup: `docs/docs/2_platform/3_deployment_guide/11_realm_mail/`. Tests:
`uv run pytest infra/deployment/tests/test_keycloak_realm_mail.py`.

**Login theme restarts Keycloak**: production Keycloak (`start`) reads a theme's messages and `theme.properties` once
and keeps them until it restarts, while a changed or new `.ftl` shows at once. The Keycloak image tag rarely changes, so
a release that changes only the theme would leave the old texts in place (#2718). `generate_compose.py` therefore hashes
every file it writes under `configs/keycloak/themes/aihub` (`keycloak_theme_files`) into the keycloak service label
`aihub.keycloak-theme-digest` (non-dev stages only; `start-dev` caches nothing). A new theme changes the label, and
`docker compose up` recreates Keycloak. A new theme file must come from `CONFIG_SPECS` or `STATIC_COPY_FILES`, or the
digest misses it. Tests: `uv run pytest infra/deployment/tests/test_keycloak_theme_digest.py`.

**Federated-user gate**: users who sign in through an identity provider must never get a password, or "Forgot password"
would let them skip Entra's MFA and conditional access and keep access after Entra disables them. A Hardcoded Role
mapper on every identity provider grants `AIHubFederatedUser` (`managed/10-roles`) on each sign-in, sync mode `FORCE`.
The managed `federated-user-gate-browser` sub-flow (in `browser-aihub-forms`, after the password form) and
`federated-user-gate-reset` (in `reset-credentials-aihub`, bound as `resetCredentialsFlow` like `browserFlow`) deny that
role. The reset gate sits **after** the mail step on purpose: denying at the address form would reveal which addresses
belong to federated users. A new bootstrap identity provider needs the mapper in `identity-providers.json.j2`; the
entrypoint adds it to existing ones. `reset-credentials-aihub` replicates the built-in reset flow and must be reviewed
on Keycloak major upgrades. Tests: `uv run pytest infra/deployment/tests/test_keycloak_federated_user_gate.py`.

The `aihub-api-service` service account (`managed/60-service-accounts.json.j2`) carries a fixed set of
`realm-management` client roles. The current minimum required for the API to function correctly is:

```
view-identity-providers, manage-users, view-users, query-users,
query-groups, view-groups, view-realm, view-clients
```

`view-realm` and `view-clients` are required by the realm-role-members endpoint
(`GET /admin/realms/{realm}/roles/{role}/users`) used to resolve sysadmin status. Role changes here now reach running
deployments on the next start.

**External knowledge writer** (`managed/30-clients.json.j2`): a client-credentials client for external systems that
upload documents into tenant knowledge databases, its id and secret from `KEYCLOAK_KNOWLEDGE_WRITER_CLIENT_ID` /
`_SECRET`. It needs the `tenants` default scope and the `account` audience mapper, or the API rejects its tokens. Never
create such a client by hand: keycloak-config-cli deletes every client not in this file. Its tenant groups and tenant
role are operational config, see `docs/docs/6_code_deep_dive/2_keycloak_configuration/`. Set them up BEFORE the writer's
first API call:

- **Upload role.** In each target tenant, give the service-account user a role that holds only
  `aihub.user.service.knowledge` (the service gate) and `aihub.admin.knowledge.<db>.<namespace>` (what `initiate` and
  `validate` require). `AIHubUser` gets 403. `AIHubKnowledgeAdmin` can also create and delete databases.
- **Startup tenant.** `/tenants/<startup tenant>` is a realm default group, so the service-account user starts out in
  the startup tenant. A user without roles in a tenant gets the signup roles on its first call there, or the admin roles
  if it is the tenant's first member. Remove the user from that group, or give it a harmless role there first.

**AIHubAccess gate**: `Post Broker Login - AIHubAccess Check` only runs for users brokered through an external IdP, so
`browser-aihub` carries its own CONDITIONAL `aihub-access-gate-browser` sub-flow (deny unless the user has
`AIHubAccess`) right after the REQUIRED authenticate wrapper and before the Langfuse gate. It is the only `AIHubAccess`
check for local realm users (username/password and their SSO-cookie sessions). Both gates use the same deny message.

**Langfuse sysadmin gate**: the `langfuse` client carries the marker client scope `langfuse-sysadmin-gate` (default
scope, no mappers). It activates a conditional deny sub-flow — deny unless the user has `AIHubSysAdmin` — in the custom
`browser-aihub` flow (bound as the realm browser flow) and in the `Post Broker Login - AIHubAccess Check` flow. The
whole gate is **managed** config: the flows, the authenticator configs and the realm `browserFlow` binding live in
`managed/40-auth-flows.json.j2`, the marker scope in `managed/20-client-scopes.json.j2`, and its attachment to the
`langfuse` client in `managed/30-clients.json.j2`. keycloak-config-cli reconciles them on every start (no `kcadm` in the
entrypoint), so already-running instances converge on the next restart. The `browserFlow` binding lives in the managed
auth-flows file (not bootstrap realm settings) precisely so kcc rebinds it every start — activating the gate on existing
deployments, not just on the first `--import-realm`. See ADR
`docs/arc42/decisions/2026_06_11_langfuse_access_restricted_to_sysadmins.md`. The `browser-aihub` flow replicates the
built-in browser flow and must be reviewed on Keycloak major upgrades. Structural caveat: the authentication
alternatives (cookie, IdP redirector, forms) are nested in a REQUIRED sub-flow — never place a CONDITIONAL sub-flow at
the same level as ALTERNATIVE executions, or Keycloak ignores the alternatives and login breaks for all clients.

## Env Var Conventions

- `.env.dev` — local development template; `make setup` turns it into `.env` with `setup-env.sh`, which fills every
  generated-secret placeholder with a fresh random value and resolves `${VAR}` references. It holds no literal secret: a
  secret takes the same placeholder as in `.env.prod`, a value derived from one references it as `'${VAR}'`, and
  `make check-env` fails otherwise. Tests: `uv run pytest infra/deployment/tests/test_env_secrets.py`
- `.env.prod` — production template (all secrets as `REPLACE_WITH_RANDOM_STRING` placeholders)
- **No `${VAR:-default}` in templates** — all defaults must be in `.env.dev` / `.env.prod`, except the two sanctioned
  groups below
- Internal Docker hostnames are hardcoded in the Jinja2 template as variables (e.g.,
  `NATS_ENDPOINT = "nats://nats:4222"`) — never use env vars for Docker-to-Docker communication
- Only external/override endpoints (for services running on the host outside Docker) use env vars
- **The analyzer sizing variables (`PRESIDIO_ANALYZER_CPUS`, `_MEMORY`, `_WORKERS`, `_THREADS`, `_TORCH_THREADS`,
  `_TIMEOUT_SECONDS`) are sanctioned `${VAR:-default}` too.** An unset CPU or memory limit renders as an empty string,
  which stops Compose from parsing the whole file, so every `docker compose` call without `--env-file` (CI's cleanup
  step, the session-start hook, the commands in the docs and skills) would fail; an empty worker count stops gunicorn.
  Keep them out of `.env` (commented out only), or `make check-env` fails.
- **`OTEL_DEPLOYMENT_ENVIRONMENT` / `OTEL_HOST_NAME` are sanctioned `${VAR:-default}` as well.** The collector's
  `resource/deployment` processor stamps them onto every pipeline, and an *empty* value makes that processor fail to
  build — which exits the collector. Every service that exports OTLP now declares `depends_on: otel-collector`, so an
  unset var no longer merely drops telemetry: it holds up the app plane. Values are written per-VM into the stage's
  environment file by `aihub-playbook`'s `env.j2`; the stage-name fallback is what keeps a non-Ansible deploy starting
  at all. Do not "fix" it by moving the default to `.env.prod`.

### Which collector owns which signal

Two collectors run on a deployed VM and it matters which one you change:

| Collector                       | Owner          | Handles                                                                    |
| ------------------------------- | -------------- | -------------------------------------------------------------------------- |
| `otel-collector` (this compose) | aihub-core     | OTLP from the instrumented Python services → SigNoz + Langfuse             |
| `otel-collector-docker`         | aihub-playbook | `docker_stats`, health events, and **third-party container stdout/stderr** |

App services export to `http://otel-collector-backend:4317` (a `backend`-only alias on this collector; the bare
container name also resolves on `egress`, where ICC is disabled), so the playbook's collector never sees their telemetry
— that is why `resource/deployment` has to exist here too. `rclone` is dual-homed the same way and the rclone pipeline
sits on `egress` too, so the pipeline targets `http://rclone-backend:5572`. Any service a caller on `egress` reaches
must be called through such a `backend`-only alias. Conversely, **do not add a `filelog` receiver for container logs
here**: the playbook already tails them (via `/var/log/docker-logs/*` symlinks, so records carry the container *name*
and the VM's real `host.name`), and a second tailer would ingest every line twice into a paid backend.

## Traefik Configuration

**Priority hierarchy** (defined in template header):

| Range      | Purpose                                          |
| ---------- | ------------------------------------------------ |
| 10000-9000 | System/infrastructure (ACME challenges)          |
| 8000-7000  | Security/auth (OAuth callbacks, auth APIs)       |
| 6000-5000  | API routes (specific APIs at 6000, general 5000) |
| 4000-3000  | Application features (admin UIs, management)     |
| 2500-1500  | Static content/assets                            |
| 1000-500   | Service-specific catch-alls, subdomain routing   |
| 400-1      | Fallback (domain catch-all, HTTP→HTTPS redirect) |

- Docker provider via `docker-socket-proxy` (never direct Docker socket access)
- `local`/`build`: mkcert self-signed certs — generate with `make local-cert`
- `nightly`/`latest`: Let's Encrypt ACME auto-renewal
- Admin tools use `oauth2proxy-{service}` sidecar between Traefik and the service for OIDC auth. All of
  `litellm.${DOMAIN}` goes through `oauth2proxy-litellm` (router `litellm-admin`, priority 1000), inference paths
  included: `litellm` itself carries no Traefik labels and sits on `proxy` only for outbound traffic. Do not give it a
  public router again: a user's LiteLLM key used from outside skips the Hub's model access rules, and the keys derived
  from the user id alone in earlier releases are still valid. External clients use the Hub's `/api/v1/active/openai`
- The `api` container carries a second router, `api-figures` (priority 6100): `/hub-figures/` on the **OpenWebUI** host,
  rewritten by `replacePathRegex` to the API's figure route, so the browser sends OpenWebUI's session cookie with figure
  requests from sources. The regex accepts only a tenant id, a 24-character thread id and a bucket name before the key;
  keep it that strict. k8s deployments need the same rule in their ingress, and the `dev` stage (no Traefik) has none,
  so figures show only on `local`/`build` and deployed stages
- The oauth2-proxy image is upstream `quay.io/oauth2-proxy/oauth2-proxy`, mirrored under the pinned tag in
  `compose-config.yml`. Our only change, the sign-in button colour, is `templates/oauth2-proxy/sign_in.html`, mounted
  via `OAUTH2_PROXY_CUSTOM_TEMPLATES_DIR`: on a version bump, copy upstream's `pkg/app/pagewriter/sign_in.html` of the
  new tag and re-apply the `is-custom` button class
- `auth.${DOMAIN}/admin` and `/realms/master` go through the `keycloak-admin` router, which allows only
  `KEYCLOAK_ADMIN_ALLOWED_SOURCE_RANGES`
- `security-headers@file` sends `X-Frame-Options: DENY`, except on the `web-auth` and `sysadmin-web-auth` routers
  (`/{locale}/auth/*`), which use `auth-route-security-headers@file` with `SAMEORIGIN`. The frontend loads
  `/{locale}/auth/renew` in a hidden same-origin iframe for its SSO session probe and silent renew; under `DENY` the
  probe always times out, users with an expired Keycloak session keep a stale login, and the OpenWebUI iframe then signs
  in through Entra inside the frame, where OpenWebUI loses its OAuth state (`mismatching_state`).

## Adding a New Service

1. Add image tag to `compose-config.yml` (dict with per-stage tags, or flat string for infra)
2. Add service definition to `templates/docker-compose.yml.j2` with appropriate `{% if %}` stage guards
3. Assign to correct network zone(s) based on what the service needs to reach
4. Add a healthcheck (all services must have one)
5. Add logging config: `logging: { driver: json-file, options: { max-size: "10m", max-file: "2" } }`
6. If the service needs config: create a template in `templates/configs/`, register output in `generate_compose.py`
7. If admin UI: add `oauth2proxy-{service}` sidecar + Traefik labels (copy existing pattern)
8. Run `make generate-compose`
9. Commit template changes + config changes + ALL regenerated files

## Adding a New Agent or Pipeline

Streamlined workflow — CI auto-discovers from `compose-config.yml`:

1. Add entry to `image_tags` in `compose-config.yml`:
   ```yaml
   my_new_agent:
     build: localbuild
     local: my_new_agent:latest
     nightly: my_new_agent:nightly
     latest: my_new_agent:latest
   ```
2. Add service block in `templates/docker-compose.yml.j2` (copy an existing agent service block)
3. Run `make generate-compose`
4. CI (`build-agents.yml`) automatically discovers and builds the new service

## Sysadmin Subdomain

The system-administration plane (`packages/sysadmin-api`, `packages/sysadmin-web` — AGPL-3.0-or-later) is served on its
**own subdomain** `sysadmin.${DOMAIN}`, separate from the main app on `${DOMAIN}`. Routing is **path-split** via
Traefik: `sysadmin-web` (static SPA) serves `/` and `sysadmin-api` serves `/api/v1` (priority 6000, above the web
catch-alls, mirroring the main `api`/`web` priority pattern). Both share the **same Keycloak realm and `aihub-frontend`
client** as the main app, so the realm SSO cookie spans `${DOMAIN}` and `sysadmin.${DOMAIN}` — the realm import (see
Keycloak Operator Notes) adds the `sysadmin.${DOMAIN}` redirect URIs / web origins. Let's Encrypt SANs must include
`sysadmin.${DOMAIN}` before the first prod deploy.

`compose-config.yml` keys are **hyphenated** (`sysadmin-api`, `sysadmin-web`) — not `sysadmin_api`. The key must equal
the published image name because `set-latest.yml` auto-discovery requires `image_tags[k].latest == "{k}:latest"` and
retags `ghcr.io/.../{k}`. Because the hyphen is not a valid Jinja attribute identifier, the template uses bracket access
(`image_tags['sysadmin-api'][stage]`); `get_service_version` already uses bracket access.

To add another management plane in future, follow the same recipe: hyphenated `compose-config.yml` key (== image ==
package dir), a service block on the `sysadmin.${DOMAIN}` host (or a new subdomain) with bracket-access image tags, the
per-package `LICENSE` + `LICENSES.md` row, and the `build-sysadmin.yml` matrix / `lint-pr.yml` matrices extended.

## Key Files

- **Config (source of truth)**: `deployment/compose-config.yml`
- **Generator**: `deployment/generate_compose.py`
- **Main template**: `deployment/templates/docker-compose.yml.j2`
- **Config templates**: `deployment/templates/configs/`
- **Generated compose files**: `infra/docker-compose.{stage}{.gpu}.yml`
- **Generated service configs**: `infra/configs/`
- **Env templates**: `.env.dev`, `.env.prod`
- **ADR (network isolation)**: `docs/arc42/decisions/2025_12_22_docker_network_isolation.md`
- **ADR (deployment architecture)**: `docs/arc42/decisions/2025_08_11_containerized_deployment_architecture.md`
