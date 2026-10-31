import logging
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr

from swiss_ai_hub.bot.persistence.entities.path_entity import PathEntity
from swiss_ai_hub.bot.routes.bot_in_the_loop.bot_in_the_loop_path_seeder import BotInTheLoopPathSeeder
from swiss_ai_hub.bot.routes.bot_in_the_loop.bot_in_the_loop_settings import BotInTheLoopSettings

PATH = "/api/v1/bot_in_the_loop/response"


@pytest.fixture
def upsert(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    mock = AsyncMock()
    monkeypatch.setattr(PathEntity, "upsert", mock)
    return mock


def _settings(**overrides: str) -> BotInTheLoopSettings:
    values = {"APP_ID": "app-id", "APP_PASSWORD": "secret", "TENANT_ID": "tenant-id", "SLACK_TOKEN": "xoxb-token"}
    values.update(overrides)
    return BotInTheLoopSettings(
        APP_ID=values["APP_ID"],
        APP_PASSWORD=SecretStr(values["APP_PASSWORD"]),
        TENANT_ID=values["TENANT_ID"],
        SLACK_TOKEN=SecretStr(values["SLACK_TOKEN"]),
    )


@pytest.mark.asyncio
async def test_should_write_the_credentials_when_the_deployment_sets_them(upsert: AsyncMock) -> None:
    assert await BotInTheLoopPathSeeder.seed(_settings(), PATH) is True

    kwargs = upsert.call_args.kwargs
    assert kwargs["path"] == PATH
    assert kwargs["slack_token"] == "xoxb-token"
    credentials = kwargs["credentials"]
    assert (credentials.APP_TYPE, credentials.APP_ID, credentials.APP_PASSWORD, credentials.APP_TENANTID) == (
        "SingleTenant",
        "app-id",
        "secret",
        "tenant-id",
    )


@pytest.mark.asyncio
async def test_should_pass_no_slack_token_when_experts_answer_in_teams_only(upsert: AsyncMock) -> None:
    await BotInTheLoopPathSeeder.seed(_settings(SLACK_TOKEN=""), PATH)

    assert upsert.call_args.kwargs["slack_token"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["APP_ID", "APP_PASSWORD", "TENANT_ID"])
async def test_should_leave_the_database_untouched_when_a_credential_is_missing(
    upsert: AsyncMock, missing: str
) -> None:
    assert await BotInTheLoopPathSeeder.seed(_settings(**{missing: ""}), PATH) is False

    upsert.assert_not_awaited()


@pytest.mark.asyncio
async def test_should_warn_with_the_missing_variables_when_credentials_are_partly_set(
    upsert: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        await BotInTheLoopPathSeeder.seed(_settings(APP_PASSWORD=""), PATH)

    assert "BOT_IN_THE_LOOP_APP_PASSWORD" in caplog.text


@pytest.mark.asyncio
async def test_should_stay_silent_when_no_credential_is_set(
    upsert: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        await BotInTheLoopPathSeeder.seed(_settings(APP_ID="", APP_PASSWORD="", TENANT_ID="", SLACK_TOKEN=""), PATH)

    assert caplog.records == []


def test_should_read_the_credentials_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT_IN_THE_LOOP_APP_ID", "app-id")
    monkeypatch.setenv("BOT_IN_THE_LOOP_APP_PASSWORD", "secret")
    monkeypatch.setenv("BOT_IN_THE_LOOP_TENANT_ID", "tenant-id")
    monkeypatch.delenv("BOT_IN_THE_LOOP_SLACK_TOKEN", raising=False)

    settings = BotInTheLoopSettings()

    assert settings.is_configured
    assert settings.SLACK_TOKEN.get_secret_value() == ""
