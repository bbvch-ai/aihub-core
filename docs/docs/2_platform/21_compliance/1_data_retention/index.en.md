---
title: Data Retention Policies
---

## Data retention strategy

The platform implements a tiered retention strategy:

**Ephemeral data (30-day automatic deletion)**: High-performance working memory stored in Redis expires automatically.
Execution-specific data provides a fixed 30-day window for debugging. Conversational memory uses a sliding 30-day
expiration that resets with each access.

**Workflow events (dual constraints)**: NATS JetStream manages workflow events with both time-based (30 days) and
capacity-based (10 million messages) limits. In high-throughput deployments, events may be deleted before the 30-day
limit when capacity is reached.

**Permanent storage (manual lifecycle management)**: NoSQL storage retains conversation history indefinitely without
automatic expiration. Organizations must implement explicit data lifecycle policies aligned with regulatory requirements
and business needs.

**Operational implications**: Organizations have a 30-day window for forensic analysis of workflow execution details.
Critical execution information should be persisted to permanent storage before the 30-day threshold for long-term
retention. Compliance investigations requiring workflow reconstruction are limited to the available retention window.

**Dagster operational logs (separate retention track)**: Verbose Python logger entries (`DEBUG`, `INFO`, `WARNING`)
emitted by pipelines and agents and transient framework-internal events (`HANDLED_OUTPUT`, `LOADED_INPUT`,
`ENGINE_EVENT`, `ASSET_MATERIALIZATION_PLANNED`, `STEP_OUTPUT`) are pruned automatically by the platform's continuous
maintenance subsystem to prevent unbounded Postgres growth. Default retention windows are 7 days for `DEBUG`, 60 days
for `INFO`/`WARNING`, and 30 days for transient framework events; configurable per deployment via
`DAGSTER_*_LOG_RETENTION_DAYS` environment variables. Asset materializations, step success/failure, and run records are
**never** pruned by this subsystem — they remain available for the lifetime of the deployment unless deleted explicitly.
See [Backup and Recovery](../../3_deployment_guide/4_backup_and_recovery/#continuous-postgres-maintenance) for details.

**LLM gateway spend logs (LiteLLM)**: LiteLLM writes one spend-log row for every call through the gateway: its cost, the
tokens, the model, the user and tenant ids, request tags, the client IP address, timing and status. The text of prompts
and responses is stored only where `LITELLM_STORE_PROMPTS_IN_SPEND_LOGS=true`, which is off by default. A job inside
LiteLLM deletes the rows older than `LITELLM_SPEND_LOG_RETENTION_DAYS` (default 90 days) every night at 02:00 (UTC
unless the container sets `TZ`). A night when LiteLLM is not running at that time is skipped, and the next run deletes
everything that expired meanwhile. `0` deletes every row at each run, and no number keeps rows forever; set a large
number instead. LiteLLM's daily usage totals, which its usage views and the cost reports read, hold no prompt text and
are kept indefinitely. Rows written before the upgrade that introduced these settings keep their text until they expire,
and backups hold copies for `BACKUP_RETENTION_DAYS`. Langfuse traces keep prompts separately (see
[Low-Level Traces](../../12_auditing/2_low_level_traces/)). LiteLLM's own `STORE_PROMPTS_IN_SPEND_LOGS` variable must
stay unset: it turns prompt storage on whatever `LITELLM_STORE_PROMPTS_IN_SPEND_LOGS` says. See
[Updates and maintenance](../../3_deployment_guide/6_updates_and_maintenance/#litellm-spend-log-retention) for the
upgrade steps.
