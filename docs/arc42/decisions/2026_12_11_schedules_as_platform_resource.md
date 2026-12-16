# Schedules as a Platform Resource

Replaces decision 2 of [Cron-Scheduled Agent Runs](2026_08_11_cron_scheduled_agent_runs.md) and amends its decisions 4,
5, 6 and 9 and its amendment of 2026-11-03.

## Context

Since #1580 a schedule was the `cron` field on an agent profile. That gave one schedule per profile, no owner, no
tenant, no pause, and the profile form as the only place to edit it. Issue
[#2655](https://github.com/bbvch-ai/aihub-core/issues/2655) turns a schedule into a record of its own, managed on a
Schedules page, as the base for personal schedules (#2656) and for showing results (#2657).

The scheduler engine stays as it is: the leader lease, the per-occurrence claims, the 15-minute catch-up window,
retention, and the run ceilings checked when a schedule is saved. Agents still opt in by handling `CronStartEvent`.

## Decision Drivers

- **Several schedules per profile**, each firing on its own times (AC2).
- **Resuming must not fire the runs missed while paused** (AC4).
- **Existing profile schedules keep running across the upgrade** (AC3), without duplicates or lost catch-up.
- **No regression of aihub-core-private#377**: no client may be able to compute a scheduled thread's id.
- **Retention must stay unable to delete history that is not a scheduled run's.**

## Decision

### 1. A schedule is a `ScheduleEntity` record

The `schedules` collection holds one Beanie document per schedule: kind (`system` today, so #2656 can add `personal`
without a migration), name, target profile (`agent_class`, `agent_id`), cron, tenant, creator, active flag,
`effective_since`, `thread_id`, and the last run with its outcome. The profile's `cron` field, `CronInput` and the cron
check in `InstanceConfigHelper` are removed. `is_schedulable` stays: it decides which profiles a schedule can target.

The cron is stored **raw** and parsed when read (`ScheduleEntity.parsed_cron()`), because rows migrated from a profile
may not validate and must still load, so the page can show them as invalid. The API only writes values that pass
`CronSchedule`.

The next run is computed on every read (`CronScheduleCalculator.next_occurrences`), so it cannot go stale. "Last run"
means the scheduler started the run, not that it finished; reporting that is #2657.

### 2. `effective_since` keeps missed runs from firing

The scheduler never fires an occurrence at or before a schedule's `effective_since`. It is set on create, on resume and
on every cron change. Each schedule's window starts at `max(window_start, effective_since)`, in all three places that
enumerate occurrences: firing, the report of occurrences dropped while a class was offline, and the count of occurrences
the catch-up clamp discarded. Without the last two, a new or resumed schedule would be logged as having dropped runs it
was never meant to have.

### 3. Claims and threads per schedule

The claim key becomes `fired:{schedule_id}:{occurrence}`, so two schedules of one profile due in the same minute both
fire. Each schedule fires into its own thread. A new schedule's thread id is `HMAC-SHA256(k, "schedule/{schedule_id}")`
cut to 12 bytes, keyed like the profile threads of the 2026-11-03 amendment but under a domain of its own, so no profile
id string can map to a schedule's thread. The schedule id is returned by the API, so a plain hash would let anyone
create the thread before the first run.

The thread id is **stored** on the schedule rather than recomputed. Retention prunes the threads of every schedule,
paused and skipped ones included, so their old runs fall under the retention window too; this used to be safe because
the ids were recomputed from live profiles. It now rests on an invariant: only the server sets `thread_id`. The create
path and the migration are its only writers, nothing updates it, no request DTO has the field and they forbid unknown
fields, the API never returns it, and a unique index keeps two schedules off one thread.

`CronStartEvent` gains `schedule_id`, optional because discovery's `POST .../CronStartEvent` route, a manual trigger,
has no schedule behind it.

### 4. The upgrade migration

`ProfileCronScheduleMigration` runs at API start, before the scheduler. For each profile with a schedule it inserts a
system schedule in the profile's tenant, with no creator, under an id derived from the profile, writing every field with
`$setOnInsert` so replicas starting together converge on the first write. It then removes `cron` from the profile only
while the profile still holds what was read; a failed removal is retried on the next start. A migrated schedule keeps
the profile's existing thread, so its history stays together. An invalid cron is migrated raw and shown as invalid
rather than dropped, so the admin keeps a trace of it.

A profile has no `tenant_id`, but it records the tenant it was made in, and the schedule goes there so that tenant's
admins keep seeing and stopping it. A tenant's default profile names it in `default_for_tenant_id`. Otherwise creating a
profile gave the creator's tenant a role holding the profile's admin rule `aihub.admin.agent.{class}.{id}` (#1482, which
predates schedules), and the one tenant holding such a role is used. Roles are matched by that rule, not by the
`{AgentId}Admin` name, which PascalCases the agent id, so two ids can share it, and which an admin can give any role. A
tenant counts only if its own ceiling grants admin on the profile too, since a tenant admin can put any rule into one of
their roles and would otherwise claim another tenant's profile; a role without a tenant, which only a row written around
MongoEngine can be, is skipped rather than stopping the start. A profile that resolves to no tenant or to several, such
as one seeded or created by a script, goes to the startup tenant with a warning.

The `cronInput` form element is removed with the field. Agent class forms stored by discovery before the upgrade still
list it, and reading such a form fails validation, which would stop the API at its first read of stored forms. So
`RetiredCronElementMigration` removes the element from every stored class form right after the Mongo connection. An
agent still on the old image cannot store it again: its discovery answer no longer parses, so its class stays offline
until it is replaced.

A migrated schedule gets `effective_since = migration time − max_catchup`. That floor never limits a window, which never
starts before `now − max_catchup`, so the runs due while the API restarted are still caught up. Reading the stored
watermark instead would behave the same, but would tie the migration to the scheduler's Redis keys and need a cold-start
fallback that changes nothing.

### 5. Access

Every route of `ScheduleController` needs `aihub.admin.service.schedule`; the service also needs admin access to the
target profile, `aihub.admin.agent.{class}.{id}`, which no path parameter names. Listing shows the acting tenant's
schedules whose profile the user administers; another tenant's schedule is reported as missing. `AIHubAdmin` already
holds the rule. `AIHubAgentAdmin` gets it in its seeded definition, and `AgentAdminScheduleRuleMigration` adds it to
existing roles still exactly as seeded, since seeding never edits a stored role (aihub-core-private#401). The page is
shown in the navigation to holders of the admin rule only, until #2656 brings a user-level rule.

### 6. Ceilings per schedule

`ScheduleAdmission` counts per schedule. `SCHEDULER_MAX_RUNS_PER_PROFILE_PER_MONTH` becomes
`SCHEDULER_MAX_RUNS_PER_SCHEDULE_PER_MONTH`, without an alias. The total ceiling counts every other *active* schedule,
so resuming a paused one is checked again. Editing a schedule is checked only when its cron changes and it is active:
the cron is compared parsed, so a migrated one stored without `timezone` is not taken as changed by a rename, and a
paused schedule is checked when it resumes. Many schedules on one profile are bounded by the total ceiling.

### 7. `cronstrue` for the plain-language description

The Schedules page describes a cron in plain words with `cronstrue`, which ships de, en, fr and it, uses Sunday as 0 and
combines day of month and day of week with OR, as croniter does.

## Consequences

**Positive**

- Several schedules per profile, each with its own owner, tenant, pause state, thread and last run.
- Runs missed while paused are never fired, by construction rather than by a check at resume time.
- A run that failed to start is visible on the page, not only in the log.

**Negative**

- **Some migrated schedules land in the startup tenant.** A profile whose tenant cannot be told (no role holding its
  admin rule in a tenant whose ceiling grants it, or such roles in several tenants) migrates there, and other tenants'
  admins do not see that schedule. The migration logs each such profile.
- **Schedules have a tenant, profiles do not.** An admin in tenant B with admin rights on profile P cannot see P's
  schedules in tenant A and may create a second one without knowing; the page does not warn, because that would reveal
  another tenant's schedules. Deleting P deletes its schedules in every tenant, including ones the deleting admin cannot
  see. Both go away if profiles become tenant-scoped.
- **Deleting a tenant deletes its schedules** in the sysadmin tenant-deletion path, which therefore initialises Beanie.
  There is no scheduler-side tenant check.
- **The upgrade can duplicate a run in two cases**, because the two claim key formats never match. Old and new versions
  share the lease, the watermark and the key prefix, so their ticks run one after another and mixed versions alone cause
  none. A leader that dies mid-tick before advancing the watermark has every occurrence of that tick fired again:
  usually at most one per schedule, up to 15 for an every-minute schedule if the dying tick was a catch-up tick. A tick
  that outruns its lease (decision 7 of the old ADR) can overlap one of the other version. Both can only happen once,
  while both versions run during the upgrade; no code handles legacy keys.
- **The AIHubAgentAdmin migration touches only untouched roles.** Edited and custom roles need the rule added by hand,
  and an admin who removes it from an untouched role gets it back at each start until the migration is deleted.
- **Agent state per schedule.** Each schedule has its own thread and so its own `ThreadContext`. A blueprint that must
  not run twice at once on one profile needs its own lock, as `MailboxRunLease` is for the email classification agent.
- Deleting a schedule leaves its thread and events, as deleting a profile always has.
- **The total ceiling can be overshot by concurrent saves.** It is checked before a schedule is written, so two creates
  or resumes at the same moment can each pass and together exceed `SCHEDULER_MAX_TOTAL_RUNS_PER_MONTH`; the scheduler
  re-checks only the per-schedule ceiling, so the overshoot stays until an admin acts. The profile save path had the
  same race. An atomic check would need a lock around every schedule write, which is out of proportion for an
  operational ceiling.
- **A refused save names only the deployment's limit.** The total spans every tenant, so the message does not say how
  many runs are already scheduled, and a preview counts an edited schedule out only when the caller could edit it.
- A schedule's thread carries its name: the first run creates it under that name, and a rename renames it.

## Related

- Issue [#2655](https://github.com/bbvch-ai/aihub-core/issues/2655) — this change
- Issue [#2656](https://github.com/bbvch-ai/aihub-core/issues/2656) — personal schedules, built on this
- Issue [#2657](https://github.com/bbvch-ai/aihub-core/issues/2657) — where scheduled results show up
- [Cron-Scheduled Agent Runs](2026_08_11_cron_scheduled_agent_runs.md) — the decisions this replaces and amends
