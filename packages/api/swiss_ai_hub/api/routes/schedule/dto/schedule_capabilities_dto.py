from typing import Annotated

from pydantic import BaseModel, Field


class ScheduleCapabilitiesDTO(BaseModel):
    """What the caller may do on the Schedules page beyond their own personal schedules.

    Decided by the API, under the tenant ceiling and the sysadmin bypass, which the page cannot reproduce from the
    rules it sees.
    """

    is_schedule_admin: Annotated[
        bool,
        Field(description="May create system schedules and see, pause and delete every user's personal schedules."),
    ]
