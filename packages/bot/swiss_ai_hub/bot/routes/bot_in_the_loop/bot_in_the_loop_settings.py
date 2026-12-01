from typing import Annotated

from pydantic import Field, SecretStr
from swiss_ai_hub.core.settings import EnvironmentSettings


class BotInTheLoopSettings(EnvironmentSettings):
    """
    The Azure Bot credentials for bot-in-the-loop, set by the deployment so that connecting the expert channels needs
    no write into the bot's database by hand. Unset, the bot keeps whatever its database already holds.
    """

    model_config = EnvironmentSettings.create_settings_config("BOT_IN_THE_LOOP_")

    APP_ID: Annotated[str, Field(description="Application (client) ID of the Azure Bot's Entra app registration.")] = ""
    APP_PASSWORD: Annotated[SecretStr, Field(description="Client secret of that app registration.")] = SecretStr("")
    TENANT_ID: Annotated[str, Field(description="Entra tenant the single-tenant app registration belongs to.")] = ""
    SLACK_TOKEN: Annotated[
        SecretStr,
        Field(description="Bot User OAuth Token (xoxb-...) of the Slack app; empty when experts answer in Teams only."),
    ] = SecretStr("")

    @property
    def missing_credentials(self) -> list[str]:
        values = {
            "BOT_IN_THE_LOOP_APP_ID": self.APP_ID,
            "BOT_IN_THE_LOOP_APP_PASSWORD": self.APP_PASSWORD.get_secret_value(),
            "BOT_IN_THE_LOOP_TENANT_ID": self.TENANT_ID,
        }
        return [name for name, value in values.items() if not value]

    @property
    def is_configured(self) -> bool:
        return not self.missing_credentials
