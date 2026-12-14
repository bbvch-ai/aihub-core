from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.scheduling import CronSchedule

from swiss_ai_hub.api.routes.schedule.dto.schedule_create_request import MAX_MESSAGE_LENGTH
from swiss_ai_hub.api.routes.schedule.dto.schedule_scope import ScheduleScope


class ScheduleUpdateRequest(BaseModel):
    """A schedule's new name and cron, and a personal one's message and scope.

    The target profile and the kind are fixed: the runs already live in the schedule's thread.
    """

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=200, description="Shown on the Schedules page.")]
    cron: Annotated[CronSchedule, Field(description="When the schedule fires.")]
    message: Annotated[
        str | None,
        Field(
            min_length=1,
            max_length=MAX_MESSAGE_LENGTH,
            description="A personal schedule's new message; required for one, refused for a system schedule.",
        ),
    ] = None
    scope: Annotated[
        ScheduleScope | None,
        Field(description="A personal schedule's new scope; refused for a system schedule."),
    ] = None
