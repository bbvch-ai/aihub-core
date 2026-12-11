import asyncio
import logging

from swiss_ai_hub.core.persistence.scheduling.schedule_entity import ScheduleEntity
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

    Two ceilings, because they answer different questions. The per-schedule one bounds a single schedule
    and defaults to the tightest expression cron can produce, so out of the box it rejects nothing that
    can be written. The aggregate one bounds every active schedule together — 400 hourly schedules are
    288,000 runs a month and each of them is unremarkable on its own — and defaults to off, because the
    right total depends on how many agents a deployment runs and what they cost. A profile carrying many
    schedules is bounded by the aggregate one.

    Deliberately not a spend limit. This bounds how often an agent starts, not what it does once started
    (#1766) or what it costs over time (#1767, #1452, #441). A run-count ceiling cannot see the run that
    loops fifty times, and pretending otherwise is how a guard ends up trusted for a job it cannot do.
    """

    @staticmethod
    async def rejection_reason(
        schedule: CronSchedule,
        schedule_id: str | None = None,
        settings: SchedulerSettings | None = None,
    ) -> str | None:
        """Why this schedule may not be saved or resumed, or None if it may.

        `schedule_id` names the stored schedule being edited or resumed, so it is not counted against
        itself; None for a schedule that does not exist yet. Returns prose rather than raising, so the
        HTTP layer owns its own status code.

        The counting runs in a worker thread. It steps croniter once per run, about 90k steps a second, so
        with a total ceiling of 100k it takes a second or two — on the event loop that would stall every
        request the API serves, and the Schedules editor asks for a verdict on every edit. Only the
        database read stays on the loop.
        """
        settings = settings or SchedulerSettings()

        # Bounded by whichever ceiling can actually reject something. One more than a ceiling is all that
        # has to be counted to know it was passed, which keeps an absurd expression cheap to refuse — and
        # when no ceiling is enforced there is nothing to count for, so an admin's save waits on nothing.
        budget = ScheduleAdmission._counting_budget(settings)
        if budget is None:
            return None

        others = await ScheduleEntity.find_active() if settings.enforced_total_ceiling is not None else []
        return await asyncio.to_thread(ScheduleAdmission._verdict, schedule, schedule_id, others, budget, settings)

    @staticmethod
    def _counting_budget(settings: SchedulerSettings) -> int | None:
        """How far the schedule being saved has to be counted, or None if neither ceiling can reject it.

        Counting to a ceiling nothing can reach is not free: confirming an every-minute schedule sits
        within the default 43,200 means stepping croniter 43,200 times, about half a second, spent inside
        the request an admin is waiting on to reach an answer that was never in doubt.
        """
        ceilings = [c for c in (settings.enforced_schedule_ceiling, settings.enforced_total_ceiling) if c is not None]
        return max(ceilings) + 1 if ceilings else None

    @staticmethod
    def _verdict(
        schedule: CronSchedule,
        schedule_id: str | None,
        others: list[ScheduleEntity],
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

        ceiling = settings.enforced_total_ceiling
        if ceiling is None:
            return None

        already_scheduled = ScheduleAdmission._runs_scheduled_elsewhere(others, schedule_id, ceiling)
        total = already_scheduled + runs
        if total <= ceiling:
            return None

        # Counting stops once the ceiling is passed, so past that point the figure is a floor and not a
        # total. Saying so is the difference between a number an admin can act on and one that quietly
        # understates their estate by an order of magnitude.
        floor = "at least " if already_scheduled > ceiling else ""
        return (
            f"this schedule would bring all scheduled agents to {floor}{total} runs per 30 days, over "
            f"this deployment's limit of {ceiling}; {floor}{already_scheduled} are already scheduled "
            f"elsewhere"
        )

    @staticmethod
    def _runs_scheduled_elsewhere(others: list[ScheduleEntity], schedule_id: str | None, budget: int) -> int:
        """Runs every *other* active schedule produces in 30 days, counted no further than `budget`.

        The schedule being saved is excluded by id so an edit is measured against its siblings rather
        than against its own previous value, which would make raising a schedule impossible once the
        total sat near the ceiling. Paused schedules do not run, so they do not count; resuming one is
        checked again.

        Bounded, like every other enumeration this subsystem does over a span it does not control: once
        the running total has passed the ceiling the verdict cannot change, so counting on would only
        make a rejection slower to reach.
        """
        counted = 0
        for stored in others:
            if schedule_id is not None and str(stored.id) == schedule_id:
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
