from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import Field

from swiss_ai_hub.core.settings.environment_settings import EnvironmentSettings


class DeploymentSettings(EnvironmentSettings):
    """Where the people a deployment serves are. A language never says it: German is spoken in several countries whose
    taxes, laws and emergency numbers differ."""

    # `env_ignore_empty`: compose passes both variables through, so a `.env` older than them hands over empty strings.
    model_config = EnvironmentSettings.create_settings_config("DEPLOYMENT_") | {"env_ignore_empty": True}

    COUNTRY: Annotated[
        str,
        Field(
            description="English name of the country agents answer for when a question depends on one and names none.",
            min_length=1,
        ),
    ] = "Switzerland"
    TIMEZONE: Annotated[ZoneInfo, Field(description="IANA time zone that decides which day today is for agents.")] = (
        ZoneInfo("Europe/Zurich")
    )
