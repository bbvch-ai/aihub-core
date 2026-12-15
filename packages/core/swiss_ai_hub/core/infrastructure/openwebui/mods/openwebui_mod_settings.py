import json
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import NoDecode

from swiss_ai_hub.core.settings.environment_settings import EnvironmentSettings


class OpenWebuiModSettings(EnvironmentSettings):
    model_config = EnvironmentSettings.create_settings_config("OPENWEBUI_MODS_")

    DEFAULTS: Annotated[
        list[str],
        NoDecode,  # Let EnvironmentSettings remove dotenv quotes before JSON decoding.
        Field(
            max_length=64,
            description="JSON array of bundled mod IDs enabled until a tenant saves its own configuration.",
        ),
    ] = []

    @field_validator("DEFAULTS", mode="before")
    @classmethod
    def _parse_defaults(cls, value: object) -> object:
        return json.loads(value) if isinstance(value, str) else value
