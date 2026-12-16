import asyncio
from datetime import UTC, datetime

from beanie import PydanticObjectId
from bson.errors import InvalidId
from fastapi import HTTPException
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.infrastructure import trace_fn
from swiss_ai_hub.core.persistence import ScheduleActor, ScheduleEntity, ScheduleKind, ThreadEntity
from swiss_ai_hub.core.persistence.agents import AgentClassEntity
from swiss_ai_hub.core.persistence.agents.agent_config_entity_document import AgentConfigEntityDocument
from swiss_ai_hub.core.scheduling import (
    CronSchedule,
    CronScheduleCalculator,
    ScheduleAdmission,
    ScheduleOwnerResolver,
    SchedulerSettings,
)

from swiss_ai_hub.api.routes.schedule.dto.schedule_capabilities_dto import ScheduleCapabilitiesDTO
from swiss_ai_hub.api.routes.schedule.dto.schedule_create_request import ScheduleCreateRequest
from swiss_ai_hub.api.routes.schedule.dto.schedule_dto import ScheduleDTO
from swiss_ai_hub.api.routes.schedule.dto.schedule_preview_dto import SchedulePreviewDTO
from swiss_ai_hub.api.routes.schedule.dto.schedule_preview_request import SchedulePreviewRequest
from swiss_ai_hub.api.routes.schedule.dto.schedule_scope import ScheduleScope
from swiss_ai_hub.api.routes.schedule.dto.schedule_status import ScheduleStatus
from swiss_ai_hub.api.routes.schedule.dto.schedule_target_dto import ScheduleTargetDTO
from swiss_ai_hub.api.routes.schedule.dto.schedule_update_request import ScheduleUpdateRequest
from swiss_ai_hub.api.routes.schedule.schedule_access import ScheduleAccess

_PREVIEW_RUNS = 5


class ScheduleService:
    """The tenant's schedules, as the caller may see and change them (see `ScheduleAccess` for who may do what).

    A schedule lives in one tenant, but the profile it starts belongs to none, so every read and write checks both:
    the schedule in the acting tenant, and the caller's access to it.
    """

    @staticmethod
    @trace_fn
    async def list_schedules(user: UserIdentity, t: LocaleHandler) -> list[ScheduleDTO]:
        """A schedule admin sees the tenant's schedules, every user's personal ones included; anyone else their own."""
        access = ScheduleAccess(user)
        tenant_id = ScheduleService._tenant_id(user)
        candidates = (
            await ScheduleEntity.find_for_tenant(tenant_id)
            if access.is_schedule_admin
            else await ScheduleEntity.find_for_owner(tenant_id, user.id)
        )
        return await ScheduleService._to_dtos([s for s in candidates if access.can_view(s)], access, t)

    @staticmethod
    def capabilities(user: UserIdentity) -> ScheduleCapabilitiesDTO:
        return ScheduleCapabilitiesDTO(is_schedule_admin=ScheduleAccess(user).is_schedule_admin)

    @staticmethod
    @trace_fn
    async def get_schedule(user: UserIdentity, schedule_id: str, t: LocaleHandler) -> ScheduleDTO:
        access = ScheduleAccess(user)
        schedule = await ScheduleService._visible_schedule(access, schedule_id)
        return (await ScheduleService._to_dtos([schedule], access, t))[0]

    @staticmethod
    @trace_fn
    async def create_schedule(user: UserIdentity, request: ScheduleCreateRequest, t: LocaleHandler) -> ScheduleDTO:
        access = ScheduleAccess(user)
        schedule_id = PydanticObjectId()
        now = datetime.now(UTC)
        schedule = ScheduleEntity(
            id=schedule_id,
            kind=request.kind,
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
        match request.kind:
            case ScheduleKind.SYSTEM:
                ScheduleService._require_schedule_admin(access)
                ScheduleService._require_admin_on_target(access, request.agent_class, request.agent_id)
            case ScheduleKind.PERSONAL:
                ScheduleService._require_owner_may_run(access, request.agent_class, request.agent_id)
                ScheduleService._apply_personal_fields(
                    schedule, access, request.message, request.scope or ScheduleScope()
                )
                schedule.owner = ScheduleActor.from_user(user)
                schedule.locale = t.locale
        await ScheduleService._require_runnable_profile(request.kind, request.agent_class, request.agent_id)
        await ScheduleService._require_admissible(request.cron, None, schedule.owner, schedule.tenant_id)
        await schedule.insert()
        return (await ScheduleService._to_dtos([schedule], access, t))[0]

    @staticmethod
    @trace_fn
    async def update_schedule(
        user: UserIdentity, schedule_id: str, request: ScheduleUpdateRequest, t: LocaleHandler
    ) -> ScheduleDTO:
        access = ScheduleAccess(user)
        schedule = await ScheduleService._editable_schedule(access, schedule_id)
        ScheduleService._apply_kind_fields(schedule, access, request)
        # Compared parsed rather than raw: a migrated cron may be stored without `timezone` or with extra keys, and
        # would then never equal the request's dump, so a rename alone would move the floor and face the ceiling.
        cron_changed = request.cron != schedule.parsed_cron()
        # The owner check in `_apply_kind_fields` just passed, so the block no longer holds; lifting it makes the
        # schedule count against the ceilings again, which it did not while blocked.
        unblocks = schedule.blocked_reason is not None
        if schedule.active and (cron_changed or unblocks):
            # A paused schedule fires nothing, and resuming it checks again.
            await ScheduleService._require_admissible(
                request.cron, str(schedule.id), schedule.owner, schedule.tenant_id
            )
        if cron_changed:
            schedule.cron = request.cron.model_dump()
            # Occurrences of the old cron that fell due before the edit are not owed by the new one.
            schedule.effective_since = datetime.now(UTC)
        schedule.blocked_reason = None
        renamed = request.name != schedule.name
        schedule.name = request.name
        schedule.updated_by = ScheduleActor.from_user(user)
        await schedule.save_changes()
        if renamed:
            # The thread takes the schedule's name when the first run creates it; keep it in step afterwards.
            await ThreadEntity.rename_if_exists(schedule.thread_id, schedule.name)
        return (await ScheduleService._to_dtos([schedule], access, t))[0]

    @staticmethod
    @trace_fn
    async def set_active(user: UserIdentity, schedule_id: str, active: bool, t: LocaleHandler) -> ScheduleDTO:
        """Pauses or resumes a schedule. Resuming moves `effective_since` to now, so the runs missed while it was
        paused are never fired, and checks the total ceiling again, since paused schedules do not count toward it."""
        access = ScheduleAccess(user)
        if active:
            schedule = await ScheduleService._editable_schedule(access, schedule_id)
        else:
            schedule = await ScheduleService._visible_schedule(access, schedule_id)
        if active and not schedule.active:
            cron = schedule.parsed_cron()
            if cron is None:
                raise HTTPException(status_code=400, detail="The stored schedule is not valid; edit it first.")
            if schedule.kind == ScheduleKind.PERSONAL:
                ScheduleService._require_owner_may_run(access, schedule.agent_class, schedule.agent_id)
            await ScheduleService._require_admissible(cron, str(schedule.id), schedule.owner, schedule.tenant_id)
            schedule.effective_since = datetime.now(UTC)
            # The owner check just passed, so the reason the last occurrence was not started no longer holds.
            schedule.blocked_reason = None
        schedule.active = active
        schedule.updated_by = ScheduleActor.from_user(user)
        await schedule.save_changes()
        return (await ScheduleService._to_dtos([schedule], access, t))[0]

    @staticmethod
    @trace_fn
    async def delete_schedule(user: UserIdentity, schedule_id: str) -> None:
        """Deletes the schedule; its thread and events stay, as a deleted profile's always have."""
        schedule = await ScheduleService._visible_schedule(ScheduleAccess(user), schedule_id)
        await schedule.delete()

    @staticmethod
    @trace_fn
    async def preview(user: UserIdentity, request: SchedulePreviewRequest) -> SchedulePreviewDTO:
        """Only a schedule the caller could edit is left out of the totals; any other id counts as a new schedule.

        An edited schedule is checked as what it is; a new one as the kind the request names, a personal one with
        the caller as its owner, so the editor warns about the owner ceiling before Save does.
        """
        edited = await ScheduleService._editable_schedule_or_none(ScheduleAccess(user), request.schedule_id)
        if edited is not None:
            schedule_id, owner = str(edited.id), edited.owner
        else:
            schedule_id = None
            owner = ScheduleActor.from_user(user) if request.kind == ScheduleKind.PERSONAL else None
        return SchedulePreviewDTO(
            next_runs=CronScheduleCalculator.next_occurrences(request.cron, datetime.now(UTC), _PREVIEW_RUNS),
            rejection_reason=await ScheduleService._rejection_reason(
                request.cron, schedule_id, owner, ScheduleService._tenant_id(user)
            ),
        )

    @staticmethod
    @trace_fn
    async def list_targets(user: UserIdentity, kind: ScheduleKind, t: LocaleHandler) -> list[ScheduleTargetDTO]:
        """The profiles a schedule of this kind may be aimed at.

        System: of a schedulable class, administered by the caller. Personal: a chat agent the caller may use, as
        their runs will (without the sysadmin bypass). Offline classes count, since a schedule outlives a restart
        of its agent. Profiles that saving would refuse are left out.
        """
        access = ScheduleAccess(user)
        if kind == ScheduleKind.SYSTEM:
            ScheduleService._require_schedule_admin(access)
        classes = [entity.agent_class for entity in await AgentClassEntity.get_all() if entity.runs_schedules_of(kind)]
        if not classes:
            return []
        owner_checker = AccessChecker.from_user(access.as_run_owner())
        return [
            ScheduleTargetDTO.from_profile(profile, t)
            for profile in await AgentConfigEntityDocument.find_for_classes(classes)
            if (
                access.administers_target(profile.agent_class, profile.agent_id)
                if kind == ScheduleKind.SYSTEM
                else owner_checker.has_access_to_agent(profile.agent_class, profile.agent_id)
            )
        ]

    @staticmethod
    def _apply_kind_fields(schedule: ScheduleEntity, access: ScheduleAccess, request: ScheduleUpdateRequest) -> None:
        match schedule.kind:
            case ScheduleKind.PERSONAL:
                if request.message is None:
                    raise HTTPException(status_code=400, detail="A personal schedule needs a message.")
                # The check every due occurrence repeats: the scope check below covers the agent, not the personal
                # rule, and the route's own check lets a sysadmin through on the bypass no run gets.
                ScheduleService._require_owner_may_run(access, schedule.agent_class, schedule.agent_id)
                scope = request.scope if request.scope is not None else ScheduleScope.from_rules(schedule.scope or [])
                ScheduleService._apply_personal_fields(schedule, access, request.message, scope)
            case ScheduleKind.SYSTEM:
                if request.message is not None or request.scope is not None:
                    raise HTTPException(status_code=400, detail="A system schedule takes no message and no scope.")

    @staticmethod
    def _apply_personal_fields(
        schedule: ScheduleEntity, access: ScheduleAccess, message: str | None, scope: ScheduleScope
    ) -> None:
        """Sets the message and the scope, the target always in it. A scope reaching past the owner's own access
        is refused rather than trimmed, so the page never shows a scope the runs would not have."""
        scope = scope.with_agent(schedule.agent_class, schedule.agent_id)
        refused = scope.outside_access_of(AccessChecker.from_user(access.as_run_owner()))
        if refused:
            raise HTTPException(
                status_code=403, detail=f"Forbidden: the scope names what you may not use: {', '.join(refused)}."
            )
        schedule.message = message
        schedule.scope = scope.to_rules()

    @staticmethod
    async def _editable_schedule_or_none(access: ScheduleAccess, schedule_id: str | None) -> ScheduleEntity | None:
        """The schedule if the id names one in the acting tenant the caller may edit, else None."""
        if schedule_id is None or not PydanticObjectId.is_valid(schedule_id):
            return None
        schedule = await ScheduleEntity.find_in_tenant(
            ScheduleService._tenant_id(access.user), PydanticObjectId(schedule_id)
        )
        return schedule if schedule is not None and access.can_edit(schedule) else None

    @staticmethod
    def _tenant_id(user: UserIdentity) -> str:
        return user.acting_within_tenant.id

    @staticmethod
    def _require_schedule_admin(access: ScheduleAccess) -> None:
        if not access.is_schedule_admin:
            raise HTTPException(status_code=403, detail="Forbidden: system schedules need the schedule admin rule.")

    @staticmethod
    def _require_admin_on_target(access: ScheduleAccess, agent_class: str, agent_id: str) -> None:
        if not access.administers_target(agent_class, agent_id):
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: scheduling needs admin access to the agent '{agent_class}/{agent_id}'.",
            )

    @staticmethod
    def _require_owner_may_run(access: ScheduleAccess, agent_class: str, agent_id: str) -> None:
        """The check the scheduler repeats at every due occurrence, so a schedule saved now does not block at once."""
        reason = ScheduleOwnerResolver.block_reason(access.as_run_owner(), agent_class, agent_id)
        if reason is not None:
            raise HTTPException(status_code=403, detail=f"Forbidden: {reason.value}.")

    @staticmethod
    async def _schedule_in_tenant(user: UserIdentity, schedule_id: str) -> ScheduleEntity:
        try:
            object_id = PydanticObjectId(schedule_id)
        except InvalidId:
            raise HTTPException(status_code=404, detail=f"Schedule '{schedule_id}' not found.")
        schedule = await ScheduleEntity.find_in_tenant(ScheduleService._tenant_id(user), object_id)
        if schedule is None:
            raise HTTPException(status_code=404, detail=f"Schedule '{schedule_id}' not found.")
        return schedule

    @staticmethod
    async def _visible_schedule(access: ScheduleAccess, schedule_id: str) -> ScheduleEntity:
        """The schedule in the acting tenant, if the caller may see it.

        Another tenant's schedule, and another user's personal one, is reported as missing, so its existence is not
        revealed. A system schedule on a profile the caller does not administer is a 403, as before #2656.
        """
        schedule = await ScheduleService._schedule_in_tenant(access.user, schedule_id)
        if schedule.kind == ScheduleKind.SYSTEM:
            ScheduleService._require_schedule_admin(access)
            ScheduleService._require_admin_on_target(access, schedule.agent_class, schedule.agent_id)
        elif not access.can_view(schedule):
            raise HTTPException(status_code=404, detail=f"Schedule '{schedule_id}' not found.")
        return schedule

    @staticmethod
    async def _editable_schedule(access: ScheduleAccess, schedule_id: str) -> ScheduleEntity:
        schedule = await ScheduleService._visible_schedule(access, schedule_id)
        if not access.can_edit(schedule):
            raise HTTPException(
                status_code=403, detail="Forbidden: only its owner may change or resume a personal schedule."
            )
        return schedule

    @staticmethod
    async def _require_runnable_profile(kind: ScheduleKind, agent_class: str, agent_id: str) -> None:
        if await AgentConfigEntityDocument.find_for_class_and_id(agent_class, agent_id) is None:
            raise HTTPException(status_code=404, detail=f"Agent instance '{agent_class}/{agent_id}' not found.")
        class_entity = await AgentClassEntity.get_by_agent_class(agent_class)
        if class_entity is None or not class_entity.runs_schedules_of(kind):
            raise HTTPException(status_code=400, detail=f"The agent '{agent_class}' cannot run a {kind} schedule.")

    @staticmethod
    async def _require_admissible(
        cron: CronSchedule, schedule_id: str | None, owner: ScheduleActor | None, tenant_id: str
    ) -> None:
        rejection = await ScheduleService._rejection_reason(cron, schedule_id, owner, tenant_id)
        if rejection:
            raise HTTPException(status_code=400, detail=f"Schedule rejected: {rejection}")

    @staticmethod
    async def _rejection_reason(
        cron: CronSchedule, schedule_id: str | None, owner: ScheduleActor | None, tenant_id: str
    ) -> str | None:
        """A personal schedule is also counted with its owner's others in the tenant; a system one has no owner."""
        return await ScheduleAdmission.rejection_reason(
            cron,
            schedule_id=schedule_id,
            owner_id=owner.user_id if owner is not None else None,
            tenant_id=tenant_id if owner is not None else None,
        )

    @staticmethod
    async def _to_dtos(schedules: list[ScheduleEntity], access: ScheduleAccess, t: LocaleHandler) -> list[ScheduleDTO]:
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
                kind=schedule.kind,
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
                    editable=access.can_edit(schedule),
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
        kind: ScheduleKind,
        class_entity: AgentClassEntity | None,
        online_threshold: datetime,
        profile_exists: bool,
        over_limit: bool,
    ) -> ScheduleStatus:
        """In the order the scheduler checks: an offline agent comes last, because its runs resume once it is back."""
        if not profile_exists:
            return ScheduleStatus.PROFILE_MISSING
        if class_entity is None or not class_entity.runs_schedules_of(kind):
            return ScheduleStatus.AGENT_NOT_SCHEDULABLE
        if over_limit:
            return ScheduleStatus.OVER_LIMIT
        if not class_entity.is_online_since(online_threshold):
            return ScheduleStatus.AGENT_OFFLINE
        return ScheduleStatus.OK
