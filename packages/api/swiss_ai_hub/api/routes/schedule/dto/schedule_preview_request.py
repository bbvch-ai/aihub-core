from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.persistence import ScheduleKind
from swiss_ai_hub.core.scheduling import CronSchedule


class SchedulePreviewRequest(BaseModel):
    """A cron being edited, checked before it is saved."""

    model_config = ConfigDict(extra="forbid")

    cron: Annotated[CronSchedule, Field(description="The cron to preview.")]
    schedule_id: Annotated[
        str | None,
        Field(description="The schedule being edited, so its runs are not counted against it; None for a new one."),
    ] = None
    kind: Annotated[
        ScheduleKind,
        Field(
            description="The kind of a new schedule; a personal one is also checked against the caller's own "
            "ceiling. An edited schedule is checked as the kind it is."
        ),
    ] = ScheduleKind.SYSTEM
