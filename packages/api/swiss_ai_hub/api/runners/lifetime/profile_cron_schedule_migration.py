import logging
from datetime import UTC, datetime
from typing import Any

from beanie import PydanticObjectId
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.persistence import (
    AgentConfigEntityDocument,
    AgentInstanceRef,
    ScheduleEntity,
    ScheduleKind,
    ThreadEntity,
)
from swiss_ai_hub.core.scheduling import CronSchedule, SchedulerSettings

logger = logging.getLogger(__name__)

PROFILE_CRON_KEY = "cron"


class ProfileCronScheduleMigration:
    """Turns the schedule stored in a profile's `cron` field into a system schedule of its own (#2655).

    Runs before the scheduler starts, on every replica at once, so it is safe to race: the schedule's id is derived from
    the profile and every field is written with `$setOnInsert`, and the key is removed only while the profile still
    holds what was read. A failed removal is retried on the next start, which finds the schedule already there.
    """

    def __init__(self, tenant_id: str, settings: SchedulerSettings | None = None) -> None:
        self._tenant_id = tenant_id
        self._max_catchup = (settings or SchedulerSettings()).max_catchup

    async def run(self) -> list[str]:
        """Migrates every profile still carrying a schedule; returns the ones it created a schedule for."""
        # One instant for every profile. Set this far back, the floor never limits a tick's window, which never
        # starts before `now - max_catchup`, so runs due while the API restarted are still caught up.
        effective_since = datetime.now(UTC) - self._max_catchup
        created: list[str] = []
        for profile in await AgentConfigEntityDocument.find_with_config_key(PROFILE_CRON_KEY):
            raw = profile.config_data[PROFILE_CRON_KEY]
            if not CronSchedule.is_unscheduled(raw) and await self._create_schedule(profile, raw, effective_since):
                created.append(f"{profile.agent_class}/{profile.agent_id}")
            await self._remove_key(profile)
        return created

    async def _create_schedule(self, profile: AgentConfigEntityDocument, raw: Any, effective_since: datetime) -> bool:
        cron = raw if isinstance(raw, dict) else {"value": raw}
        schedule = ScheduleEntity(
            id=ScheduleEntity.migrated_schedule_id(profile.agent_class, profile.agent_id),
            kind=ScheduleKind.SYSTEM,
            name=profile.name.in_locale(LocaleHandler.DEFAULT_LOCALE) or profile.agent_id,
            agent_class=profile.agent_class,
            agent_id=profile.agent_id,
            cron=cron,
            tenant_id=self._tenant_id,
            effective_since=effective_since,
            # The profile's existing keyed thread, so the runs fired before the upgrade stay in one history.
            thread_id=PydanticObjectId(
                ThreadEntity.scheduled_thread_id(
                    AgentInstanceRef(agent_class=profile.agent_class, agent_id=profile.agent_id)
                )
            ),
        )
        if schedule.parsed_cron() is None:
            # Kept rather than dropped, so the admin sees the schedule they once configured and can fix it.
            logger.warning(
                "The schedule of %s/%s is not valid; migrating it as an invalid schedule that will not fire",
                profile.agent_class,
                profile.agent_id,
            )
        created = await ScheduleEntity.insert_if_absent(schedule)
        # The profile's runs fired into a thread named "Scheduled runs"; it now belongs to this schedule. Renamed
        # even when the schedule already existed, since a start that died after the insert left the old name, and
        # to the stored name, which an admin may have changed since.
        stored = await ScheduleEntity.get(schedule.id)
        if stored is not None:
            await ThreadEntity.rename_if_exists(stored.thread_id, stored.name)
        return created

    @staticmethod
    async def _remove_key(profile: AgentConfigEntityDocument) -> None:
        config_data = {key: value for key, value in profile.config_data.items() if key != PROFILE_CRON_KEY}
        await AgentConfigEntityDocument.replace_config_data_if_unchanged(profile.id, profile.config_data, config_data)
