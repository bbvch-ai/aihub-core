import logging

from swiss_ai_hub.bot.persistence.entities.path_entity import Credentials, PathEntity
from swiss_ai_hub.bot.routes.bot_in_the_loop.bot_in_the_loop_settings import BotInTheLoopSettings

logger = logging.getLogger(__name__)

AZURE_CREDENTIAL_COUNT = 3


class BotInTheLoopPathSeeder:
    """
    Writes the deployment's bot-in-the-loop credentials into the path entry the bot authenticates with. It runs at
    startup, before the first activity, because the bot caches its adapter per path.
    """

    @staticmethod
    async def seed(settings: BotInTheLoopSettings, path: str) -> bool:
        missing = settings.missing_credentials
        if missing:
            if len(missing) < AZURE_CREDENTIAL_COUNT:
                logger.warning(
                    "Bot-in-the-loop credentials only partly set, %s left unchanged; missing: %s",
                    path,
                    ", ".join(missing),
                )
            return False
        credentials = Credentials(
            APP_TYPE="SingleTenant",
            APP_ID=settings.APP_ID,
            APP_PASSWORD=settings.APP_PASSWORD.get_secret_value(),
            APP_TENANTID=settings.TENANT_ID,
        )
        slack_token = settings.SLACK_TOKEN.get_secret_value() or None
        await PathEntity.upsert(path=path, credentials=credentials, slack_token=slack_token)
        logger.info(
            "Bot-in-the-loop credentials for %s taken from the deployment (app %s, Slack token %s)",
            path,
            settings.APP_ID,
            "set" if slack_token else "kept as stored",
        )
        return True
