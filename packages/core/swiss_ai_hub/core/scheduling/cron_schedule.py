from typing import Annotated, Self
from zoneinfo import ZoneInfo, available_timezones

from croniter import croniter
from pydantic import BaseModel, ConfigDict, Field, model_validator


class CronSchedule(BaseModel):
    """The cron schedule of one schedule record: the five standard cron positions plus a timezone.

    The positions are kept as separate fields rather than a single "0 12 * * *" string so the Schedules
    page can offer per-position editing and presets without parsing, and so a malformed position is
    rejected at the field that caused it.

    The timezone is what makes "every day at 12:00" mean the same wall-clock time year-round: cron
    occurrences are computed in this zone and converted to UTC, so a daily schedule survives DST shifts.
    """

    # Every position is required. Defaulting them would make an unrecognised payload validate silently
    # into "every hour" and start unattended runs nobody configured. Surplus keys are tolerated: requiring
    # every position is what actually rejects an unrecognised payload, and it does so on the missing
    # fields rather than the surplus ones.
    model_config = ConfigDict(arbitrary_types_allowed=True)

    minute: Annotated[str, Field(description="Cron minute position (0-59).")]
    hour: Annotated[str, Field(description="Cron hour position (0-23).")]
    day_of_month: Annotated[str, Field(description="Cron day-of-month position (1-31).")]
    month: Annotated[str, Field(description="Cron month position (1-12).")]
    day_of_week: Annotated[str, Field(description="Cron day-of-week position (0-6, Sunday is 0).")]
    timezone: Annotated[
        str,
        Field(description="IANA timezone the cron positions are interpreted in, e.g. 'Europe/Zurich'."),
    ] = "UTC"

    @property
    def expression(self) -> str:
        """The five positions as a standard cron expression."""
        return f"{self.minute} {self.hour} {self.day_of_month} {self.month} {self.day_of_week}"

    @property
    def zone_info(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @classmethod
    def is_unscheduled(cls, raw: object) -> bool:
        """Whether a raw profile `cron` value means "no schedule" rather than a schedule that is malformed.

        Only the migration of profile schedules into schedule records (#2655) still reads that field. A
        plain falsy check is not enough: a schedule group nobody filled in was stored as blank strings,
        `{"minute": "", ..., "timezone": ""}`, which is truthy. Read as a schedule it fails validation, and
        would be migrated as a broken schedule instead of none.

        Only blankness counts as unscheduled. A non-dict is a schedule of the wrong shape and must still
        reach validation, or a bad payload would be silently ignored instead of reported.
        """
        if not raw:
            return True
        if not isinstance(raw, dict):
            return False
        return not any(str(value).strip() for value in raw.values())

    @model_validator(mode="after")
    def _validate_expression_and_timezone(self) -> Self:
        """Reject malformed crons and unknown timezones at configuration time rather than at fire time."""
        if not croniter.is_valid(self.expression):
            raise ValueError(f"Invalid cron expression: {self.expression!r}")
        if self.timezone not in available_timezones():
            raise ValueError(f"Unknown timezone: {self.timezone!r}")
        return self
