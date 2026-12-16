from typing import Annotated

from pydantic import Field, SecretStr

from swiss_ai_hub.core.settings.environment_settings import EnvironmentSettings


class StaanSettings(EnvironmentSettings):
    """How agents reach Staan, the paid European search API. Without a key the platform searches through SearXNG
    only; agents have no internet access of their own, so requests leave through the platform's filtering proxy."""

    model_config = EnvironmentSettings.create_settings_config("STAAN_")

    API_KEY: Annotated[
        SecretStr | None, Field(description="The deployment's Staan API key; empty keeps web search on SearXNG.")
    ] = None
    BASE_URL: Annotated[str, Field(description="Staan's API endpoint.")] = "https://api.staan.ai"
    PROXY_URL: Annotated[
        str | None, Field(description="The proxy requests leave the platform through; none connects directly.")
    ] = None
    TIMEOUT: Annotated[
        float, Field(description="Seconds one search may take; Staan advises 8 to 10 when full content is asked for.")
    ] = 10.0

    @property
    def is_configured(self) -> bool:
        return self.API_KEY is not None and bool(self.API_KEY.get_secret_value())
