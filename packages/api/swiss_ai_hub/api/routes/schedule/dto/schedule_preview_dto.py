from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field


class SchedulePreviewDTO(BaseModel):
    """What a cron would do if saved: its next runs, and why the deployment would refuse it, if it would."""

    next_runs: Annotated[list[datetime], Field(description="The next occurrences, in UTC.")]
    rejection_reason: Annotated[
        str | None, Field(description="Why saving this cron would be refused; None if it would be accepted.")
    ] = None
