---
title: Schedules
description: Run agent profiles automatically at set times, or schedule your own message to a chat agent. A profile can have several schedules, each paused, resumed and edited on its own.
---

# Schedules

A **schedule** starts an agent profile automatically at the times you set: every hour, every weekday at 07:30, on the
first of the month. You manage them on the **Schedules** page of the Admin UI. There are two kinds:

- A **personal schedule** sends your own message to a chat agent you can use, in your name, at each time: "Summarise
  yesterday's tickets" every weekday at 07:00.
- A **system schedule** starts an agent built to run unattended, such as the
  [Email Processing Agent](../12_email_classification_agent/). It belongs to the organisation, not to a person.

A profile can have several schedules. Each has its own times, its own pause switch and its own run history, so you can
run the same mailbox triage every five minutes during office hours and once an hour at night.

## Who can manage schedules

**Personal schedules** need the **Schedules → Use** permission (`aihub.user.service.schedule`, preset "Schedule messages
to agents"). Any role that grants all user access includes it, so the default **AIHubUser** role, and the **AIHubAdmin**
and **AIHubAgentAdmin** roles through the administer permission below. The narrower default roles, such as
**AIHubTenantUser** and **AIHubAgentUser**, do not. You can only schedule chat agents you can use, and you see and
change only your own personal schedules.

**System schedules** need two things:

- the **Schedules → Administer** permission (`aihub.admin.service.schedule`), which the **AIHubAdmin** and
  **AIHubAgentAdmin** roles include, and
- admin access to the agent profile the schedule runs.

A schedule admin also sees every user's personal schedules in the tenant and can pause or delete them, but cannot change
or resume them: their runs act in their owner's name.

Schedules belong to the tenant they were created in.

## Creating a schedule

1. Open **Schedules** and choose **New schedule**. If you are a schedule admin, choose **Personal** or **System**.
2. Give it a name and pick the agent profile.
3. For a personal schedule, write the message.
4. Choose how often it repeats: **Hourly**, **Daily**, **Weekdays**, **Weekly**, or **Custom** for any cron expression.
   The editor describes the schedule in plain words and shows the next five runs.
5. Pick the timezone. Times are read in that zone, so "every day at 08:00" stays at 08:00 across daylight-saving
   changes.
6. Save.

A new schedule starts no runs that fell due before it was saved. A schedule's agent cannot be changed later; create a
new schedule to run another agent.

## Pausing and resuming

The **Active** switch pauses a schedule. While it is paused, nothing runs. When you resume it, the runs it missed are
**not** started; it simply continues with its next time. Changing a schedule's times works the same way: occurrences of
the old times are not caught up. A paused schedule can be edited freely; the deployment's run limit is checked when you
resume it.

## Status

| Status           | Meaning                                                                                          |
| ---------------- | ------------------------------------------------------------------------------------------------ |
| Active           | Runs at the next time shown.                                                                     |
| Paused           | Does not run until resumed.                                                                      |
| Agent offline    | The agent is not running. Runs that fall due are skipped until it is back.                       |
| Cannot run       | The agent no longer supports schedules.                                                          |
| Invalid schedule | The stored schedule is not valid and never runs. This only happens to schedules from an upgrade. |
| Stopped          | The owner of a personal schedule may no longer run it. The list says why.                        |

**Last run** shows when the schedule last started a run and whether starting it succeeded. Whether the run itself
succeeded is visible in the agent's run history.

## How runs behave

- A system schedule's runs are **system runs**: they carry no user, and the agent works from its own profile
  configuration.
- A personal schedule's runs are chat messages **in the owner's name**, answered in the language the owner used when
  saving. Before each run the platform checks that the owner is still a member of the tenant, may still schedule
  messages and may still use the agent. If not, the run is not started and the schedule shows **Stopped** with the
  reason; it runs again by itself once the access is back. It shows **Stopped** until its next time comes, unless the
  owner saves or resumes it first, which checks the access at once.
- A personal run acts with everything you may use yourself, unless a
  [scoped API token](../../18_api/5_api_tokens/#agent-runs) saved the schedule: its runs then stay within that token's
  scope. Choosing the agents and knowledge a schedule's runs may use follows with
  [#2653](https://github.com/bbvch-ai/aihub-core/issues/2653).
- Each schedule's runs land in one conversation thread of their own.
- If the platform was down, runs from at most the last 15 minutes are caught up; older ones are skipped.
- Your operator can limit how often schedules may run, per schedule and in total
  (`SCHEDULER_MAX_RUNS_PER_SCHEDULE_PER_MONTH`, `SCHEDULER_MAX_TOTAL_RUNS_PER_MONTH`). The editor tells you before
  saving when a schedule would pass a limit.
- Your personal schedules together may run at most 1,500 times per 30 days by default, enough for ten daily schedules
  and an hourly one (`SCHEDULER_MAX_RUNS_PER_OWNER_PER_MONTH`). Paused schedules, and schedules you may no longer run,
  do not count.
- Deleting a schedule keeps its earlier runs. Deleting an agent profile deletes its schedules.

## Upgrading from profile schedules

Before this page existed, a schedule was a setting on the agent profile. On upgrade, each such setting becomes a
schedule in the tenant the profile was created in, named after its profile, and keeps its run history. A profile whose
tenant cannot be told, such as one created by a script, goes to the startup tenant. An invalid setting is kept as an
**Invalid schedule** so you can fix or delete it.

::: warning Personal schedules are on for most users after the upgrade
Members holding **AIHubUser**, **AIHubAdmin** or **AIHubAgentAdmin** can create personal schedules as soon as you
upgrade, with no role change. Their runs act with everything the owner may use, since a schedule cannot be limited to
some agents and knowledge yet. To keep personal schedules to some users, give the others a role without
`aihub.user.service.schedule`, for example **AIHubTenantUser** together with the agents and knowledge they need.
:::
