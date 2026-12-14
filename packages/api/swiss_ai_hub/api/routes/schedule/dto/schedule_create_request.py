from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from swiss_ai_hub.core.persistence import ScheduleKind
from swiss_ai_hub.core.scheduling import CronSchedule

from swiss_ai_hub.api.routes.schedule.dto.schedule_scope import ScheduleScope

MAX_MESSAGE_LENGTH = 4000


class ScheduleCreateRequest(BaseModel):
    """A new schedule. Unknown fields are refused, so a client cannot set what only the server may set."""

    model_config = ConfigDict(extra="forbid")

    kind: Annotated[ScheduleKind, Field(description="A system schedule, or a personal one with a message.")] = (
        ScheduleKind.SYSTEM
    )
    name: Annotated[str, Field(min_length=1, max_length=200, description="Shown on the Schedules page.")]
    agent_class: Annotated[str, Field(min_length=1, description="Class of the profile the schedule starts.")]
    agent_id: Annotated[str, Field(min_length=1, description="Id of the profile the schedule starts.")]
    cron: Annotated[CronSchedule, Field(description="When the schedule fires.")]
    message: Annotated[
        str | None,
        Field(
            min_length=1,
            max_length=MAX_MESSAGE_LENGTH,
            description="What a personal schedule sends to its chat agent; required for one, refused otherwise.",
        ),
    ] = None
    scope: Annotated[
        ScheduleScope | None,
        Field(description="What a personal schedule's runs are limited to; refused for a system schedule."),
    ] = None

    @model_validator(mode="after")
    def _personal_fields_match_kind(self) -> Self:
        if self.kind == ScheduleKind.PERSONAL and not self.message:
            raise ValueError("A personal schedule needs a message")
        if self.kind == ScheduleKind.SYSTEM and (self.message is not None or self.scope is not None):
            raise ValueError("A system schedule takes no message and no scope")
        return self
