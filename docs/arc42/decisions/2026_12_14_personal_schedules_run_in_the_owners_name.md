# Personal Schedules Run in the Owner's Name

Builds on [Schedules as a Platform Resource](2026_12_11_schedules_as_platform_resource.md), which left the `personal`
kind open for this.

## Context

Since #2655 only admins create schedules, and only for agents built to run without a message. Issue
[#2656](https://github.com/bbvch-ai/aihub-core/issues/2656) lets a user schedule a message to any chat agent they can
use. The run is an ordinary chat run started by a timer: in the owner's name, limited to a scope the owner chose, the
same kind of scope a limited API token has (#2651). Carrying that scope through the run is #2653.

A timer has no request to take an identity from, and the owner's access can change between saving the schedule and any
of its runs.

## Decision Drivers

- **A run never holds more than its owner holds at that moment**: access the owner loses, or leaving the tenant, stops
  the schedule, and the page says why.
- **A schedule never acts beyond its owner's own choice**: only the owner decides what a run sends and that it runs
  again.
- **System schedules behave exactly as before.**
- **No second scheduler**: the engine, claims, `effective_since` floor and admission stay shared.

## Decision

### 1. One record, a `personal` kind

`ScheduleEntity` gains `owner`, `message`, `locale` (the owner's language when saving) and `scope`, all `None` for a
system schedule. No migration: every existing row is a system schedule. The target must be a conversational class
(`AgentClassEntity.runs_schedules_of`), where a system schedule needs a schedulable one.

### 2. The owner is rebuilt at every due occurrence

`ScheduleOwnerResolver` reads the owner from Keycloak (account exists, tenant membership, account enabled) and the
tenant's roles, and builds the `UserIdentity` a chat request would carry, **never with the sysadmin bypass**. It then
checks the personal schedule rule (`aihub.user.service.schedule`) and use of the target agent, under the tenant ceiling.
A failure is a `ScheduleBlockReason`, not an exception. The save and resume paths apply the same check
(`ScheduleOwnerResolver.block_reason`), on the caller without the bypass, so a schedule cannot be saved in a state that
blocks at its first run.

The owner is looked up once per scheduler tick, not once per schedule: the scheduler makes one resolver per tick, and it
shares each owner's lookup (and a failed one) between that owner's schedules due in the tick, while the target agent is
still checked for each schedule. Nothing is kept across ticks, so what the owner may do is never older than a tick.

Storing the identity at save time was rejected: it would keep running with access the owner had lost.

### 3. A blocked occurrence is used up and recorded

The scheduler records the occurrence as `blocked` with its reason (`ScheduleEntity.record_run`) and starts nothing; the
claim is spent, as for a run that failed to start. The schedule stays active, so it runs again on its own once the owner
may run it, and the next started run clears the reason. The owner saving or resuming it clears the reason too, since
both run the owner check first: otherwise a weekly schedule would show "Stopped" and no next runs for up to a week after
access returned. The outcome stays `blocked`, still true of the occurrence it describes, so the page and every ceiling
read the reason, not the outcome, and a schedule cleared this way counts against the ceilings again, which is checked
on that save. Flipping `active` was rejected: the owner would have to find and resume a schedule that stopped for a
reason an admin fixed.

### 4. A run is a chat message in the owner's name

The scheduler publishes a `UserMessageEvent` holding the message, the owner and the saved locale, through the normal
distributor with the owner as the user. The schedule's thread is created with the owner as its only member, which both
satisfies the distributor's membership check and lets the owner read the runs. A personal run sends only its own
message, so it never pulls in the thread's earlier runs as history. Where the results appear is #2657.

### 5. The scope is stored as access rules, enforced by #2653

The API takes agents and knowledge databases and stores them as `aihub.user.agent.<class>.<id>` and
`aihub.user.knowledge.<db>.>`, the patterns roles and scoped tokens (#2651) use. The target is always added. A scope
naming anything the owner cannot use is refused on save rather than trimmed. Until #2653 carries the scope into the run,
a personal run acts with the owner's full access.

### 6. Who may do what

| Who                         | Personal schedules                         | System schedules                          |
| --------------------------- | ------------------------------------------ | ----------------------------------------- |
| Owner (personal rule)       | create, see, change, pause, resume, delete | none                                      |
| Schedule admin (admin rule) | see, pause, delete every user's            | as in #2655, for profiles they administer |

Every route needs the personal rule; the admin rule implies it. An admin may not change or resume another user's
personal schedule, because either would make runs act in that user's name on the admin's decision. Another user's
schedule is a 404 for a non-admin. The rule ships in the `user_schedules` preset; no seeded role receives it, since
admins grant it per role.

### 7. Each owner's personal schedules share a ceiling

`SCHEDULER_MAX_RUNS_PER_OWNER_PER_MONTH` (default 1500, 0 disables it) bounds the runs one user's active personal
schedules in one tenant produce together in 30 days. `ScheduleAdmission` checks it on save, resume and preview, next to
the per-schedule and total ceilings, and the refusal gives the owner their own numbers. Without it, anyone granted the
personal rule could have a chat agent run every minute in their name, and one user could fill the deployment's total so
that no admin could save or resume a system schedule. 1500 fits ten daily schedules and an hourly one and refuses
polling. Unlike the other ceilings it is on by default: personal schedules are new, so no save that worked before starts
failing. System schedules belong to the tenant and are not counted against anyone.

Every ceiling now leaves out blocked schedules, those whose `blocked_reason` is set: their owner may not run them, so
they cost nothing, and a deleted owner's schedules no longer hold a share of the total until someone deletes them.

## Consequences

- **Positive:** a user schedules their own chat questions; losing access stops them with a reason, and regaining it
  resumes them without anyone touching the schedule.
- **Positive:** system schedules and the engine are unchanged apart from choosing the start event by kind.
- **Negative:** each owner with a personal occurrence due in a tick costs two Keycloak calls and two role reads, plus a
  rule read per schedule. The scheduler still starts runs one after another, across every tenant of the instance in one
  tick. Measured on the dev stack (2026-12-15, the scheduler's own firing path against local Keycloak, FerretDB, Valkey
  and NATS), a start takes about 12 ms for a system schedule, 15 ms for a personal one whose owner was already looked up
  in the tick and 25–30 ms for one with a new owner. 100 personal schedules of 100 different owners due in the same
  minute start within 2.5 s, 1,000 within 30 s, against a 120 s lease. Starting runs with bounded concurrency is
  therefore not planned; it becomes worth doing only at thousands of runs due in the same minute, where the API's event
  persister also needed minutes to catch up.
- **Negative:** until #2653, the scope is stored but not applied inside the run. The page does not offer it meanwhile,
  so no one picks a limit that does nothing: a schedule created there is scoped to its target, and an edit keeps the
  stored scope. The API still accepts one.
- **Negative:** retention prunes a personal schedule's thread like any scheduled thread, so the owner's run history ages
  out with `SCHEDULER_EVENT_RETENTION_DAYS`. #2657 moves results to Open WebUI.
- **Negative:** the owner ceiling is checked on save and resume only, like the total. Lowering it leaves schedules saved
  under the old value running until they are edited, and an owner who regains access has their blocked schedules run
  again without being counted anew. Many users together can still fill `MAX_TOTAL_RUNS_PER_MONTH`; separate pools for
  system and personal runs are left open until an operator needs them.
- **Neutral:** an admin sees the message of every personal schedule in the tenant.
