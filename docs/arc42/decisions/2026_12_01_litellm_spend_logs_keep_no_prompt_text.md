# LiteLLM's Spend Log Keeps No Prompt Text, for a Period Each Deployment Sets

## Context

LiteLLM writes one row per call to its spend log (`LiteLLM_SpendLogs`). Every LiteLLM configuration we generate set
`store_prompts_in_spend_logs: true`, so each row also held the whole request and response, and with them every prompt
and answer of every user. Issue #776 had asked for the opposite ("no prompts or responses in logs, only billing
metadata") and was closed without it. ADR `2026_04_28_litellm_pipeline_message_redaction` only kept pipeline traffic
out, on purpose: "Agent, end-user, and bot traffic continue to be logged in full", for debugging. On the dev stack,
176,622 of 176,650 rows held a request (#2161).

The configurations also set `maximum_spend_logs_retention_period: 365d` with
`maximum_spend_logs_retention_interval: 30d`. LiteLLM turns the interval into a scheduler job whose first run is 30 days
after the proxy starts, and every restart starts the count again. A deployment restarted more often than every 30 days,
which every deployment updated with our releases is, never deleted a row. The prompts were therefore kept for as long as
the database existed, which no data processing agreement states.

Both settings were the same in every deployment: the LiteLLM configuration is rendered once per release, and all
customers deploy the same files.

## Decision Drivers

- What the spend log keeps, and for how long, must match what a customer's data processing agreement states.
- Cost and usage reporting must keep working: LiteLLM's usage views, the `/…/daily/activity` endpoints and the Hub's own
  cost events.
- Every deployment can set both without a new release.
- A value saved through LiteLLM's UI or database must not override them.
- No LiteLLM Enterprise features.
- The cleanup must run whatever the proxy's restarts.

## Decision

- **No prompt text by default.** `general_settings.store_prompts_in_spend_logs` reads
  `os.environ/LITELLM_STORE_PROMPTS_IN_SPEND_LOGS`, which compose passes from `.env`; `.env.prod` and `.env.dev` set
  `'false'`. LiteLLM turns it on only for `true` in any case, so an empty or mistyped value keeps prompts out. The row
  keeps the cost, tokens, model, user, customer, tags and timing, and LiteLLM's daily totals are written either way.
  LiteLLM's own `STORE_PROMPTS_IN_SPEND_LOGS` variable stays unset: it is OR-ed with the setting, so it can only turn
  prompts on.
- **A retention per deployment, in whole days.** `LITELLM_SPEND_LOG_RETENTION_DAYS` (`.env.prod` 90, `.env.dev` 30) is
  passed to the container as `LITELLM_SPEND_LOG_RETENTION_PERIOD: "${LITELLM_SPEND_LOG_RETENTION_DAYS}d"`, which
  `maximum_spend_logs_retention_period` reads. LiteLLM requires a unit and takes a bare `90` for invalid, so compose
  adds it rather than every operator, and the variable names days the way the other `*_RETENTION_DAYS` settings do. 90
  days covers a monthly invoice reconciliation with margin, while the rows keep pseudonymous personal data (user and
  tenant ids, client IP, session, tags) even without prompts; the long-term cost history lives in LiteLLM's daily
  totals, which the cleanup never touches, and in the Hub's `LLMCostEvent`.
- **A nightly cron instead of an interval.** `maximum_spend_logs_cleanup_cron: "0 2 * * *"` replaces the interval. A
  cron fires at a fixed time whatever the restarts. LiteLLM's scheduler has no time zone, so 02:00 is the container's
  local time, UTC unless the container sets `TZ`, after the 01:00 Europe/Zurich backup. Each run is bounded by LiteLLM
  (at most 500 batches of 1000 rows within 300 s), and the next run starts where it stopped.
- **The keys stay declared in the configuration file.** LiteLLM v1.106.4 lets the file own every `general_settings` key
  it declares: the UI refuses to change it (`400`, "is set in the config file and cannot be changed here") and a stored
  database value is ignored, even when the environment variable is unset. Moving the settings out of the file would hand
  them to the UI.
- `generate_compose.py` (`_validate_spend_log_settings`) fails generation, and with it CI's Env / Compose Consistency
  job, when a rendered configuration sets either value literally, has no cleanup cron or sets the interval again.
- The pipeline's redaction header stays. With prompts off it no longer changes the spend log, but it still keeps
  embedding inputs and vectors out of the OTEL and Langfuse traces, and out of the spend log wherever an operator turns
  prompts on.

## Consequences

### Positive

- New spend-log rows hold no prompt or response unless a deployment turns it on; ADR
  `2026_04_28_litellm_pipeline_message_redaction` is superseded in part, for agent, end-user and bot traffic.
- Rows are deleted after a known number of days, which a DPA can name, and the deletion survives restarts.
- Cost reports, LiteLLM's usage views and the Hub's cost events are unchanged: they read daily totals or their own
  records.

### Trade-offs

- LiteLLM's UI **Logs** page shows no request or response, and only the rows within the retention.
- Rows written before the upgrade keep their text until they expire, and backups hold copies for `BACKUP_RETENTION_DAYS`
  (#2287). The updates-and-maintenance guide gives an optional SQL that empties them sooner.
- On the first nights after the upgrade an existing deployment deletes every row older than its retention (90 days by
  default), which it never deleted before. A large backlog takes several nights, at about 500,000 rows each. Operators
  who need longer must set `LITELLM_SPEND_LOG_RETENTION_DAYS` before upgrading.
- A night LiteLLM is down at 02:00 is skipped: its scheduler keeps jobs in memory, and the one-hour misfire grace only
  covers a blocked event loop. Nothing is lost, because each run computes its cutoff when it starts, so the next night
  deletes everything older than the retention.
- Postgres reuses the space of deleted rows but does not return it to the disk; the Postgres maintenance job does not
  cover the `litellm` database.
- A wrong value fails silently. An empty value or a non-number stops the cleanup with a warning only when the job runs
  (`Invalid maximum_spend_logs_retention_period value`). LiteLLM reads only the leading number and unit, so a unit
  changes the meaning: `90d` (rendered `90dd`) is still 90 days, but `90h` keeps 90 hours and `90m` 90 minutes. `0`
  deletes every row at each run. No number keeps rows forever; set a large number instead.
- Each deployment must set both keys: aihub-playbook's `validate_env` refuses a VM whose environment lacks a key that
  `.env.prod` has. Kubernetes has no compose interpolation, so the chart must pass `LITELLM_SPEND_LOG_RETENTION_PERIOD`
  with its unit; without the variables a pod keeps no prompts and schedules no cleanup.
- With several LiteLLM replicas only one runs each cleanup: the job takes LiteLLM's Redis lock (`spend_log_cleanup`),
  which our `cache_params` Redis provides. The lock lasts 60 s against up to 300 s of work, so a replica that fires late
  can start a second, overlapping run; it deletes the same expired rows and does no harm. Our compose runs one instance;
  check the replica count in aihub-k8s.
- `maximum_spend_logs_cleanup_cron` is not among LiteLLM's typed settings, so a rename upstream would drop it without an
  error. Every LiteLLM upgrade checks the startup line `Spend log cleanup scheduled with cron: 0 2 * * *` (with
  `LITELLM_LOG=INFO`) and that a chat call's spend-log row holds no prompt (ADR
  `2026_10_22_litellm_follows_plain_release_tags`).

## Related Decisions

- `2026_04_28_litellm_pipeline_message_redaction`: pipeline traffic redacted by header; superseded in part.
- `2026_08_06_per_user_litellm_key_as_cost_attribution_carrier`: the per-user keys and tags the rows keep.
- `2026_11_09_acting_tenant_as_litellm_customer`: the customer daily totals cost reports read.
- `2026_10_22_litellm_follows_plain_release_tags`: the upgrade checks this adds to.
