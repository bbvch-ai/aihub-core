"""What an agent is told about today and the people it serves: the deployment's local day and country, never a guess."""

from datetime import UTC, date, datetime, tzinfo
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from swiss_ai_hub.core.settings import DeploymentSettings

from swiss_ai_hub.agent.capabilities.conversation.here_and_now import HereAndNow
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

MODULE = "swiss_ai_hub.agent.capabilities.conversation.here_and_now"


def _at(moment: datetime) -> HereAndNow:
    def now(zone: tzinfo) -> datetime:
        return moment.astimezone(zone)

    with patch(f"{MODULE}.datetime") as clock:
        clock.now.side_effect = now
        return HereAndNow.current()


def test_a_deployment_is_in_switzerland_unless_it_says_otherwise(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("DEPLOYMENT_COUNTRY", raising=False)
    assert HereAndNow.current().country == "Switzerland"

    monkeypatch.setenv("DEPLOYMENT_COUNTRY", "Austria")
    assert HereAndNow.current().country == "Austria"


@pytest.mark.parametrize(
    ("moment", "today"),
    [
        (datetime(2026, 12, 31, 22, 59, tzinfo=UTC), date(2026, 12, 31)),
        (datetime(2026, 12, 31, 23, 0, tzinfo=UTC), date(2027, 1, 1)),
        (datetime(2026, 7, 14, 22, 0, tzinfo=UTC), date(2026, 7, 15)),
    ],
)
def test_today_is_the_deployments_local_day_not_the_servers(
    moment: datetime, today: date, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("DEPLOYMENT_TIMEZONE", raising=False)

    assert _at(moment).today == today


def test_another_time_zone_has_another_day(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEPLOYMENT_TIMEZONE", "America/New_York")

    assert _at(datetime(2027, 1, 1, 3, 0, tzinfo=UTC)).today == date(2026, 12, 31)


def test_an_env_file_older_than_the_settings_keeps_the_defaults(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEPLOYMENT_COUNTRY", "")
    monkeypatch.setenv("DEPLOYMENT_TIMEZONE", "")

    settings = DeploymentSettings()

    assert (settings.COUNTRY, settings.TIMEZONE.key) == ("Switzerland", "Europe/Zurich")


def test_an_unknown_time_zone_is_refused(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEPLOYMENT_TIMEZONE", "Europe/Zuerich")

    with pytest.raises(ValidationError):
        DeploymentSettings()


@pytest.mark.parametrize(
    ("locale", "weekday"), [("de", "Mittwoch"), ("en", "Wednesday"), ("fr", "mercredi"), ("it", "mercoledì")]
)
def test_the_instructions_name_the_day_and_the_country_in_every_language(locale: str, weekday: str):
    text = HereAndNow(today=date(2026, 12, 23), country="Switzerland").instructions(AgentLocaleHandler(locale))

    assert weekday in text
    assert "2026-12-23" in text
    assert "Switzerland" in text
    assert "%{" not in text
