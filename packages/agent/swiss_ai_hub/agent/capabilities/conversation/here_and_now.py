from datetime import date, datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.settings import DeploymentSettings


class HereAndNow(BaseModel):
    """Today's date and the country of the people an agent serves.

    A model knows neither. Left to guess, it dates "latest" to the year its training ended and takes the country from
    the language of the question, which once made it give the fire brigade's number for an ambulance.
    """

    model_config = ConfigDict(frozen=True)

    today: Annotated[date, Field(description="The current day in the deployment's time zone.")]
    country: Annotated[str, Field(description="The country the people served are in.")]

    @classmethod
    def current(cls) -> Self:
        settings = DeploymentSettings()
        return cls(today=datetime.now(settings.TIMEZONE).date(), country=settings.COUNTRY)

    def instructions(self, t: LocaleHandler) -> str:
        """For the system prompt. It names the day and not the time, so the prompt stays the same all day and the
        provider can keep it cached."""
        return t(
            "agent.here_and_now.instructions",
            weekday=t(f"agent.here_and_now.weekdays.day_{self.today.isoweekday()}"),
            today=self.today.isoformat(),
            country=self.country,
        )
