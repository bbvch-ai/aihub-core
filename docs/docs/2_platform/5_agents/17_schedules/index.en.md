---
title: Schedules
description: Run agent profiles automatically at set times. A profile can have several schedules, each paused, resumed and edited on its own.
---

# Schedules

A **schedule** starts an agent profile automatically at the times you set: every hour, every weekday at 07:30, on the
first of the month. You manage them on the **Schedules** page of the Admin UI. Only agents built to run unattended can
be scheduled, such as the [Email Processing Agent](../12_email_classification_agent/); the profile picker lists exactly
those whose profile you administer.

A profile can have several schedules. Each has its own times, its own pause switch and its own run history, so you can
run the same mailbox triage every five minutes during office hours and once an hour at night.

## Who can manage schedules

You need two things:

- the **Schedules → Administer** permission (`aihub.admin.service.schedule`), which the **AIHubAdmin** and
  **AIHubAgentAdmin** roles include, and
- admin access to the agent profile the schedule runs.

Schedules belong to the tenant they were created in. The list shows that tenant's schedules for the profiles you can
administer.

## Creating a schedule

1. Open **Schedules** and choose **New schedule**.
2. Give it a name and pick the agent profile.
3. Choose how often it repeats: **Hourly**, **Daily**, **Weekdays**, **Weekly**, or **Custom** for any cron expression.
   The editor describes the schedule in plain words and shows the next five runs.
4. Pick the timezone. Times are read in that zone, so "every day at 08:00" stays at 08:00 across daylight-saving
   changes.
5. Save.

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

**Last run** shows when the schedule last started a run and whether starting it succeeded. Whether the run itself
succeeded is visible in the agent's run history.

## How runs behave

- Scheduled runs are **system runs**: they carry no user, and the agent works from its own profile configuration.
- Each schedule's runs land in one conversation thread of their own.
- If the platform was down, runs from at most the last 15 minutes are caught up; older ones are skipped.
- Your operator can limit how often schedules may run, per schedule and in total
  (`SCHEDULER_MAX_RUNS_PER_SCHEDULE_PER_MONTH`, `SCHEDULER_MAX_TOTAL_RUNS_PER_MONTH`). The editor tells you before
  saving when a schedule would pass a limit.
- Deleting a schedule keeps its earlier runs. Deleting an agent profile deletes its schedules.

## Upgrading from profile schedules

Before this page existed, a schedule was a setting on the agent profile. On upgrade, each such setting becomes a
schedule in the tenant the profile was created in, named after its profile, and keeps its run history. A profile whose
tenant cannot be told, such as one created by a script, goes to the startup tenant. An invalid setting is kept as an
**Invalid schedule** so you can fix or delete it.
