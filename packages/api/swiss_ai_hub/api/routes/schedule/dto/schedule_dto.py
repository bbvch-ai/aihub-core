from datetime import datetime
from typing import Annotated, Any, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.i18n import LocaleHandler, LocaleString
from swiss_ai_hub.core.persistence import (
    ScheduleActor,
    ScheduleBlockReason,
    ScheduleEntity,
    ScheduleKind,
    ScheduleRunOutcome,
)
from swiss_ai_hub.core.scheduling import CronScheduleCalculator

from swiss_ai_hub.api.routes.schedule.dto.schedule_scope import ScheduleScope
from swiss_ai_hub.api.routes.schedule.dto.schedule_status import ScheduleStatus

_UPCOMING_RUNS = 5


class ScheduleDTO(BaseModel):
    """A schedule as the Schedules page shows it. Carries no thread id: only the server may know or set it."""

    id: Annotated[str, Field(description="The schedule's id.")]
    kind: Annotated[ScheduleKind, Field(description="Who the schedule belongs to.")]
    name: Annotated[str, Field(description="Shown on the Schedules page.")]
    agent_class: Annotated[str, Field(description="Class of the profile the schedule starts.")]
    agent_id: Annotated[str, Field(description="Id of the profile the schedule starts.")]
    agent_name: Annotated[str | None, Field(description="Name of that profile, in the request's locale.")] = None
    cron: Annotated[
        dict[str, Any],
        Field(description="The stored cron positions and timezone, as stored, so an invalid one can still be edited."),
    ]
    active: Annotated[bool, Field(description="False while the schedule is paused.")]
    status: Annotated[ScheduleStatus, Field(description="Whether the schedule can fire right now.")]
    next_runs: Annotated[
        list[datetime],
        Field(description="The next occurrences, in UTC; empty for every status except ok and agent_offline."),
    ]
    last_run_at: Annotated[datetime | None, Field(description="The occurrence the scheduler last fired.")] = None
    last_run_outcome: Annotated[
        ScheduleRunOutcome | None, Field(description="Whether that occurrence's run was started.")
    ] = None
    blocked_reason: Annotated[
        ScheduleBlockReason | None,
        Field(description="Why the last due run of a personal schedule was not started, while that holds."),
    ] = None
    owner: Annotated[
        ScheduleActor | None, Field(description="Whose name a personal schedule runs in; None for a system one.")
    ] = None
    message: Annotated[str | None, Field(description="What a personal schedule sends; None for a system one.")] = None
    scope: Annotated[
        ScheduleScope | None, Field(description="What a personal schedule's runs may reach; None for a system one.")
    ] = None
    editable: Annotated[
        bool,
        Field(
            description="Whether the caller may change and resume it. An admin may see, pause and delete another "
            "user's personal schedule but not change it, since its runs act in that user's name."
        ),
    ]
    created_by: Annotated[ScheduleActor | None, Field(description="None for a schedule migrated from a profile.")] = (
        None
    )
    updated_by: Annotated[ScheduleActor | None, Field(description="Who changed it last.")] = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_entity(
        cls,
        entity: ScheduleEntity,
        *,
        agent_name: LocaleString | None,
        target_status: ScheduleStatus,
        editable: bool,
        now: datetime,
        t: LocaleHandler,
    ) -> Self:
        """Builds the DTO; the next runs are computed here, on every read, so they cannot go stale."""
        cron = entity.parsed_cron()
        if cron is None:
            status = ScheduleStatus.INVALID_SCHEDULE
        elif not entity.active:
            status = ScheduleStatus.PAUSED
        # The reason, not the outcome: an owner's save or resume clears it once the owner may run the schedule again,
        # while "Not started" stays true of the occurrence it describes.
        elif target_status.fires and entity.blocked_reason is not None:
            status = ScheduleStatus.BLOCKED
        else:
            status = target_status
        # Only where the scheduler will actually fire: listing runs it is going to skip would promise work that
        # never happens.
        next_runs = (
            CronScheduleCalculator.next_occurrences(cron, max(now, entity.effective_since), _UPCOMING_RUNS)
            if cron is not None and status.fires
            else []
        )
        return cls(
            id=str(entity.id),
            kind=entity.kind,
            name=entity.name,
            agent_class=entity.agent_class,
            agent_id=entity.agent_id,
            agent_name=t.extract(agent_name) if agent_name is not None else None,
            cron=entity.cron,
            active=entity.active,
            status=status,
            next_runs=next_runs,
            last_run_at=entity.last_run_at,
            last_run_outcome=entity.last_run_outcome,
            blocked_reason=entity.blocked_reason if status == ScheduleStatus.BLOCKED else None,
            owner=entity.owner,
            message=entity.message,
            scope=ScheduleScope.from_rules(entity.scope) if entity.scope is not None else None,
            editable=editable,
            created_by=entity.created_by,
            updated_by=entity.updated_by,
            created_at=entity.created_at,
            updated_at=entity.updated_at,
        )
