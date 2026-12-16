from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.scheduling import CronSchedule


class ScheduleUpdateRequest(BaseModel):
    """A schedule's new name and cron. The target profile is fixed: its runs already live in the schedule's thread."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=200, description="Shown on the Schedules page.")]
    cron: Annotated[CronSchedule, Field(description="When the schedule fires.")]
