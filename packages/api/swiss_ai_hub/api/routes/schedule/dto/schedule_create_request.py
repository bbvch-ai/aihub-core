from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.scheduling import CronSchedule


class ScheduleCreateRequest(BaseModel):
    """A new schedule. Unknown fields are refused, so a client cannot set what only the server may set."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=200, description="Shown on the Schedules page.")]
    agent_class: Annotated[str, Field(min_length=1, description="Class of the profile the schedule starts.")]
    agent_id: Annotated[str, Field(min_length=1, description="Id of the profile the schedule starts.")]
    cron: Annotated[CronSchedule, Field(description="When the schedule fires.")]
