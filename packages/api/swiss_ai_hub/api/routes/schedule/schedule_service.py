import asyncio
from datetime import UTC, datetime

from beanie import PydanticObjectId
from bson.errors import InvalidId
from fastapi import HTTPException
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.infrastructure import trace_fn
from swiss_ai_hub.core.persistence import ScheduleActor, ScheduleEntity, ThreadEntity
from swiss_ai_hub.core.persistence.agents import AgentClassEntity
from swiss_ai_hub.core.persistence.agents.agent_config_entity_document import AgentConfigEntityDocument
from swiss_ai_hub.core.scheduling import CronSchedule, CronScheduleCalculator, ScheduleAdmission, SchedulerSettings

from swiss_ai_hub.api.routes.schedule.dto.schedule_create_request import ScheduleCreateRequest
from swiss_ai_hub.api.routes.schedule.dto.schedule_dto import ScheduleDTO
from swiss_ai_hub.api.routes.schedule.dto.schedule_preview_dto import SchedulePreviewDTO
from swiss_ai_hub.api.routes.schedule.dto.schedule_preview_request import SchedulePreviewRequest
from swiss_ai_hub.api.routes.schedule.dto.schedule_status import ScheduleStatus
from swiss_ai_hub.api.routes.schedule.dto.schedule_target_dto import ScheduleTargetDTO
from swiss_ai_hub.api.routes.schedule.dto.schedule_update_request import ScheduleUpdateRequest

_PREVIEW_RUNS = 5


class ScheduleService:
    """The tenant's schedules, as admins of their target profiles see and change them.

    A schedule lives in one tenant, but the profile it starts belongs to none, so every read and write needs both:
    the schedule in the acting tenant, and admin access to its profile.
    """

    @staticmethod
    @trace_fn
    async def list_schedules(user: UserIdentity, t: LocaleHandler) -> list[ScheduleDTO]:
        access_checker = AccessChecker.from_user(user)
        schedules = [
            schedule
            for schedule in await ScheduleEntity.find_for_tenant(ScheduleService._tenant_id(user))
            if ScheduleService._administers_target(access_checker, schedule.agent_class, schedule.agent_id)
        ]
        return await ScheduleService._to_dtos(schedules, t)

    @staticmethod
    @trace_fn
    async def get_schedule(user: UserIdentity, schedule_id: str, t: LocaleHandler) -> ScheduleDTO:
        schedule = await ScheduleService._administered_schedule(user, schedule_id)
        return (await ScheduleService._to_dtos([schedule], t))[0]

    @staticmethod
    @trace_fn
    async def create_schedule(user: UserIdentity, request: ScheduleCreateRequest, t: LocaleHandler) -> ScheduleDTO:
        ScheduleService._require_admin_on_target(user, request.agent_class, request.agent_id)
        await ScheduleService._require_schedulable_profile(request.agent_class, request.agent_id)
        await ScheduleService._require_admissible(request.cron, schedule_id=None)

        schedule_id = PydanticObjectId()
        now = datetime.now(UTC)
        schedule = ScheduleEntity(
            id=schedule_id,
            name=request.name,
            agent_class=request.agent_class,
            agent_id=request.agent_id,
            cron=request.cron.model_dump(),
            tenant_id=ScheduleService._tenant_id(user),
            created_by=ScheduleActor.from_user(user),
            updated_by=ScheduleActor.from_user(user),
            effective_since=now,
            thread_id=PydanticObjectId(ThreadEntity.schedule_thread_id(str(schedule_id))),
        )
        await schedule.insert()
        return (await ScheduleService._to_dtos([schedule], t))[0]

    @staticmethod
    @trace_fn
    async def update_schedule(
        user: UserIdentity, schedule_id: str, request: ScheduleUpdateRequest, t: LocaleHandler
    ) -> ScheduleDTO:
        schedule = await ScheduleService._administered_schedule(user, schedule_id)
        # Compared parsed rather than raw: a migrated cron may be stored without `timezone` or with extra keys, and
        # would then never equal the request's dump, so a rename alone would move the floor and face the ceiling.
        if request.cron != schedule.parsed_cron():
            if schedule.active:
                # A paused schedule fires nothing, and resuming it checks again.
                await ScheduleService._require_admissible(request.cron, schedule_id=str(schedule.id))
            schedule.cron = request.cron.model_dump()
            # Occurrences of the old cron that fell due before the edit are not owed by the new one.
            schedule.effective_since = datetime.now(UTC)
        renamed = request.name != schedule.name
        schedule.name = request.name
        schedule.updated_by = ScheduleActor.from_user(user)
        await schedule.save_changes()
        if renamed:
            # The thread takes the schedule's name when the first run creates it; keep it in step afterwards.
            await ThreadEntity.rename_if_exists(schedule.thread_id, schedule.name)
        return (await ScheduleService._to_dtos([schedule], t))[0]

    @staticmethod
    @trace_fn
    async def set_active(user: UserIdentity, schedule_id: str, active: bool, t: LocaleHandler) -> ScheduleDTO:
        """Pauses or resumes a schedule. Resuming moves `effective_since` to now, so the runs missed while it was
        paused are never fired, and checks the total ceiling again, since paused schedules do not count toward it."""
        schedule = await ScheduleService._administered_schedule(user, schedule_id)
        if active and not schedule.active:
            cron = schedule.parsed_cron()
            if cron is None:
                raise HTTPException(status_code=400, detail="The stored schedule is not valid; edit it first.")
            await ScheduleService._require_admissible(cron, schedule_id=str(schedule.id))
            schedule.effective_since = datetime.now(UTC)
        schedule.active = active
        schedule.updated_by = ScheduleActor.from_user(user)
        await schedule.save_changes()
        return (await ScheduleService._to_dtos([schedule], t))[0]

    @staticmethod
    @trace_fn
    async def delete_schedule(user: UserIdentity, schedule_id: str) -> None:
        """Deletes the schedule; its thread and events stay, as a deleted profile's always have."""
        schedule = await ScheduleService._administered_schedule(user, schedule_id)
        await schedule.delete()

    @staticmethod
    @trace_fn
    async def preview(user: UserIdentity, request: SchedulePreviewRequest) -> SchedulePreviewDTO:
        """Only a schedule the caller could edit is left out of the total; any other id counts as a new schedule."""
        edited = await ScheduleService._editable_schedule_id(user, request.schedule_id)
        return SchedulePreviewDTO(
            next_runs=CronScheduleCalculator.next_occurrences(request.cron, datetime.now(UTC), _PREVIEW_RUNS),
            rejection_reason=await ScheduleAdmission.rejection_reason(request.cron, schedule_id=edited),
        )

    @staticmethod
    @trace_fn
    async def list_targets(user: UserIdentity, t: LocaleHandler) -> list[ScheduleTargetDTO]:
        """The profiles a schedule may be aimed at: of a schedulable class, and administered by the caller.

        Offline classes count, since a schedule outlives a restart of its agent. Profiles the caller may only use are
        left out, because saving a schedule on one would be refused.
        """
        schedulable_classes = [entity.agent_class for entity in await AgentClassEntity.get_all_schedulable()]
        if not schedulable_classes:
            return []
        access_checker = AccessChecker.from_user(user)
        profiles = await AgentConfigEntityDocument.find_for_classes(schedulable_classes)
        return [
            ScheduleTargetDTO.from_profile(profile, t)
            for profile in profiles
            if ScheduleService._administers_target(access_checker, profile.agent_class, profile.agent_id)
        ]

    @staticmethod
    async def _editable_schedule_id(user: UserIdentity, schedule_id: str | None) -> str | None:
        """The id if it names a schedule in the acting tenant whose profile the user administers, else None."""
        if schedule_id is None or not PydanticObjectId.is_valid(schedule_id):
            return None
        schedule = await ScheduleEntity.find_in_tenant(ScheduleService._tenant_id(user), PydanticObjectId(schedule_id))
        if schedule is None:
            return None
        access_checker = AccessChecker.from_user(user)
        return (
            schedule_id
            if ScheduleService._administers_target(access_checker, schedule.agent_class, schedule.agent_id)
            else None
        )

    @staticmethod
    def _tenant_id(user: UserIdentity) -> str:
        return user.acting_within_tenant.id

    @staticmethod
    def _administers_target(access_checker: AccessChecker, agent_class: str, agent_id: str) -> bool:
        return access_checker.has_access(AccessChecker.agent_instance_admin_rule(agent_class, agent_id))

    @staticmethod
    def _require_admin_on_target(user: UserIdentity, agent_class: str, agent_id: str) -> None:
        if not ScheduleService._administers_target(AccessChecker.from_user(user), agent_class, agent_id):
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: scheduling needs admin access to the agent '{agent_class}/{agent_id}'.",
            )

    @staticmethod
    async def _administered_schedule(user: UserIdentity, schedule_id: str) -> ScheduleEntity:
        """The schedule in the acting tenant, if the user administers its profile.

        Another tenant's schedule is reported as missing, so its existence is not revealed.
        """
        try:
            object_id = PydanticObjectId(schedule_id)
        except InvalidId:
            raise HTTPException(status_code=404, detail=f"Schedule '{schedule_id}' not found.")
        schedule = await ScheduleEntity.find_in_tenant(ScheduleService._tenant_id(user), object_id)
        if schedule is None:
            raise HTTPException(status_code=404, detail=f"Schedule '{schedule_id}' not found.")
        ScheduleService._require_admin_on_target(user, schedule.agent_class, schedule.agent_id)
        return schedule

    @staticmethod
    async def _require_schedulable_profile(agent_class: str, agent_id: str) -> None:
        if await AgentConfigEntityDocument.find_for_class_and_id(agent_class, agent_id) is None:
            raise HTTPException(status_code=404, detail=f"Agent instance '{agent_class}/{agent_id}' not found.")
        class_entity = await AgentClassEntity.get_by_agent_class(agent_class)
        if class_entity is None or not class_entity.is_schedulable:
            raise HTTPException(status_code=400, detail=f"The agent '{agent_class}' cannot be scheduled.")

    @staticmethod
    async def _require_admissible(cron: CronSchedule, schedule_id: str | None) -> None:
        rejection = await ScheduleAdmission.rejection_reason(cron, schedule_id=schedule_id)
        if rejection:
            raise HTTPException(status_code=400, detail=f"Schedule rejected: {rejection}")

    @staticmethod
    async def _to_dtos(schedules: list[ScheduleEntity], t: LocaleHandler) -> list[ScheduleDTO]:
        """Builds the DTOs with one profile query and one class query for the whole list.

        The status mirrors what the scheduler skips, so the page never shows a schedule as ok that will not fire.
        """
        profiles = await AgentConfigEntityDocument.find_for_instances({(s.agent_class, s.agent_id) for s in schedules})
        classes = {entity.agent_class: entity for entity in await AgentClassEntity.get_all()}
        online_threshold = await AgentClassEntity.online_threshold()
        over_limit = await ScheduleService._over_limit_ids(schedules)
        now = datetime.now(UTC)
        dtos: list[ScheduleDTO] = []
        for schedule in schedules:
            profile = profiles.get((schedule.agent_class, schedule.agent_id))
            target_status = ScheduleService._target_status(
                class_entity=classes.get(schedule.agent_class),
                online_threshold=online_threshold,
                profile_exists=profile is not None,
                over_limit=str(schedule.id) in over_limit,
            )
            dtos.append(
                ScheduleDTO.from_entity(
                    schedule,
                    agent_name=profile.name if profile else None,
                    target_status=target_status,
                    now=now,
                    t=t,
                )
            )
        return dtos

    @staticmethod
    async def _over_limit_ids(schedules: list[ScheduleEntity]) -> set[str]:
        """The schedules over the per-schedule ceiling, which the scheduler skips; empty while no ceiling is enforced.

        Counted in a worker thread for the same reason `ScheduleAdmission` is: it steps croniter once per run.
        """
        ceiling = SchedulerSettings().enforced_schedule_ceiling
        if ceiling is None:
            return set()
        return await asyncio.to_thread(ScheduleService._count_over_limit, schedules, ceiling)

    @staticmethod
    def _count_over_limit(schedules: list[ScheduleEntity], ceiling: int) -> set[str]:
        over_limit: set[str] = set()
        for schedule in schedules:
            cron = schedule.parsed_cron()
            if cron is not None and CronScheduleCalculator.runs_per_month(cron, ceiling + 1) > ceiling:
                over_limit.add(str(schedule.id))
        return over_limit

    @staticmethod
    def _target_status(
        *,
        class_entity: AgentClassEntity | None,
        online_threshold: datetime,
        profile_exists: bool,
        over_limit: bool,
    ) -> ScheduleStatus:
        """In the order the scheduler checks: an offline agent comes last, because its runs resume once it is back."""
        if not profile_exists:
            return ScheduleStatus.PROFILE_MISSING
        if class_entity is None or not class_entity.is_schedulable:
            return ScheduleStatus.AGENT_NOT_SCHEDULABLE
        if over_limit:
            return ScheduleStatus.OVER_LIMIT
        if not class_entity.is_online_since(online_threshold):
            return ScheduleStatus.AGENT_OFFLINE
        return ScheduleStatus.OK
