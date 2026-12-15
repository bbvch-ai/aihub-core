import asyncio
import logging

from swiss_ai_hub.core.persistence.scheduling.schedule_entity import ScheduleEntity
from swiss_ai_hub.core.persistence.scheduling.schedule_run_outcome import ScheduleRunOutcome
from swiss_ai_hub.core.scheduling.cron_schedule import CronSchedule
from swiss_ai_hub.core.scheduling.cron_schedule_calculator import CronScheduleCalculator
from swiss_ai_hub.core.scheduling.scheduler_settings import SchedulerSettings

logger = logging.getLogger(__name__)


class ScheduleAdmission:
    """Decides whether a schedule may be saved, from what it will cost rather than from what it has cost.

    A cron expression is a declaration, not traffic. `CronScheduleCalculator` can say exactly how many
    runs it produces before a single one has fired, so the question "is this more than this deployment
    wants?" is answerable while an admin is still looking at the form — where the answer can name the
    problem and be acted on. Measuring the same number at run time instead can only stop runs after the
    fact, silently, in a subsystem nobody is watching.

    Three ceilings, because they answer different questions. The per-schedule one bounds a single schedule
    and defaults to the tightest expression cron can produce, so out of the box it rejects nothing that
    can be written. The aggregate one bounds every active schedule together — 400 hourly schedules are
    288,000 runs a month and each of them is unremarkable on its own — and defaults to off, because the
    right total depends on how many agents a deployment runs and what they cost. A profile carrying many
    schedules is bounded by the aggregate one. The per-owner one bounds a user's personal schedules (#2656)
    together, so no one user can drain the aggregate, or have a chat agent run every minute in their name.

    Deliberately not a spend limit. This bounds how often an agent starts, not what it does once started
    (#1766) or what it costs over time (#1767, #1452, #441). A run-count ceiling cannot see the run that
    loops fifty times, and pretending otherwise is how a guard ends up trusted for a job it cannot do.
    """

    @staticmethod
    async def rejection_reason(
        schedule: CronSchedule,
        schedule_id: str | None = None,
        settings: SchedulerSettings | None = None,
        *,
        owner_id: str | None = None,
        tenant_id: str | None = None,
    ) -> str | None:
        """Why this schedule may not be saved or resumed, or None if it may.

        `schedule_id` names the stored schedule being edited or resumed, so it is not counted against
        itself; None for a schedule that does not exist yet. `owner_id` and `tenant_id` name the owner of a
        personal schedule, whose other personal schedules in the tenant it is counted with; both None for a
        system schedule. Returns prose rather than raising, so the HTTP layer owns its own status code.

        The counting runs in a worker thread. It steps croniter once per run, about 90k steps a second, so
        with a total ceiling of 100k it takes a second or two — on the event loop that would stall every
        request the API serves, and the Schedules editor asks for a verdict on every edit. Only the
        database reads stay on the loop.
        """
        if (owner_id is None) != (tenant_id is None):
            raise ValueError("A personal schedule's owner is checked within a tenant: pass both or neither")
        settings = settings or SchedulerSettings()
        owner_ceiling = settings.enforced_owner_ceiling if owner_id is not None else None

        # Bounded by whichever ceiling can actually reject something. One more than a ceiling is all that
        # has to be counted to know it was passed, which keeps an absurd expression cheap to refuse — and
        # when no ceiling is enforced there is nothing to count for, so an admin's save waits on nothing.
        budget = ScheduleAdmission._counting_budget(settings, owner_ceiling)
        if budget is None:
            return None

        others = await ScheduleEntity.find_active() if settings.enforced_total_ceiling is not None else []
        owned = (
            [s for s in await ScheduleEntity.find_for_owner(tenant_id, owner_id) if s.active]
            if owner_ceiling is not None
            else []
        )
        return await asyncio.to_thread(
            ScheduleAdmission._verdict, schedule, schedule_id, others, owned, owner_ceiling, budget, settings
        )

    @staticmethod
    def _counting_budget(settings: SchedulerSettings, owner_ceiling: int | None) -> int | None:
        """How far the schedule being saved has to be counted, or None if no ceiling can reject it.

        Counting to a ceiling nothing can reach is not free: confirming an every-minute schedule sits
        within the default 43,200 means stepping croniter 43,200 times, about half a second, spent inside
        the request an admin is waiting on to reach an answer that was never in doubt.
        """
        ceilings = [
            c
            for c in (settings.enforced_schedule_ceiling, settings.enforced_total_ceiling, owner_ceiling)
            if c is not None
        ]
        return max(ceilings) + 1 if ceilings else None

    @staticmethod
    def _verdict(
        schedule: CronSchedule,
        schedule_id: str | None,
        others: list[ScheduleEntity],
        owned: list[ScheduleEntity],
        owner_ceiling: int | None,
        budget: int,
        settings: SchedulerSettings,
    ) -> str | None:
        """The whole counting part of the check; synchronous, so it can run off the event loop."""
        runs = CronScheduleCalculator.runs_per_month(schedule, budget)

        per_schedule = settings.enforced_schedule_ceiling
        if per_schedule is not None and runs > per_schedule:
            return (
                f"this schedule runs more than {per_schedule} times per 30 days, which is more than this "
                f"deployment allows for a single schedule"
            )
        return ScheduleAdmission._owner_verdict(runs, owned, schedule_id, owner_ceiling) or (
            ScheduleAdmission._total_verdict(runs, others, schedule_id, settings.enforced_total_ceiling)
        )

    @staticmethod
    def _owner_verdict(
        runs: int, owned: list[ScheduleEntity], schedule_id: str | None, ceiling: int | None
    ) -> str | None:
        """The owner's personal schedules together, so no one user's schedules drain the deployment's runs.

        The message gives the owner's own numbers: unlike the total, they are the owner's to know.
        """
        if ceiling is None:
            return None
        already_scheduled = ScheduleAdmission._runs_scheduled_elsewhere(owned, schedule_id, ceiling)
        if already_scheduled + runs <= ceiling:
            return None
        return (
            f"your personal schedules would run more than {ceiling} times per 30 days together, which is more than "
            f"this deployment allows per user; your other active ones already run {already_scheduled} times"
        )

    @staticmethod
    def _total_verdict(
        runs: int, others: list[ScheduleEntity], schedule_id: str | None, ceiling: int | None
    ) -> str | None:
        if ceiling is None:
            return None
        already_scheduled = ScheduleAdmission._runs_scheduled_elsewhere(others, schedule_id, ceiling)
        if already_scheduled + runs <= ceiling:
            return None
        # The total counts every tenant's schedules, so the message names only the deployment's own limit: how much
        # other tenants schedule is not this admin's to know.
        return (
            f"this schedule would bring all scheduled agents of this deployment over its limit of {ceiling} runs per "
            f"30 days"
        )

    @staticmethod
    def _runs_scheduled_elsewhere(others: list[ScheduleEntity], schedule_id: str | None, budget: int) -> int:
        """Runs every *other* active schedule produces in 30 days, counted no further than `budget`.

        The schedule being saved is excluded by id so an edit is measured against its siblings rather
        than against its own previous value, which would make raising a schedule impossible once the
        total sat near the ceiling. Paused schedules do not run, so they do not count; resuming one is
        checked again. Nor do blocked ones: their owner may not run them, so they cost nothing until the
        owner may again, and a deleted owner's schedules must not hold a share of the ceiling forever.

        Bounded, like every other enumeration this subsystem does over a span it does not control: once
        the running total has passed the ceiling the verdict cannot change, so counting on would only
        make a rejection slower to reach.
        """
        counted = 0
        for stored in others:
            if schedule_id is not None and str(stored.id) == schedule_id:
                continue
            if stored.last_run_outcome == ScheduleRunOutcome.BLOCKED:
                continue

            parsed = stored.parsed_cron()
            if parsed is None:
                # Only a row migrated from a profile can hold an invalid schedule, and it never fires, so it
                # costs nothing. Refusing every save until someone finds it would be far worse.
                logger.warning(
                    "Not counting schedule %s toward the scheduled-run total: its stored schedule is not valid",
                    stored.id,
                )
                continue

            counted += CronScheduleCalculator.runs_per_month(parsed, budget - counted + 1)
            if counted > budget:
                return counted
        return counted
