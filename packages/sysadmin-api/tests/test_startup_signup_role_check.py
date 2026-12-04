"""sysadmin-api creates tenants from its own environment, so it must refuse to start on roles new tenants lack."""

from unittest.mock import patch

import pytest

from swiss_ai_hub.sysadmin_api.sysadmin_runner import SysadminApiRunner

_RUNNER = "swiss_ai_hub.sysadmin_api.sysadmin_runner"
_SETTING = "AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES"


class ReachedMongoConnect(Exception):
    """Stops the lifespan at its first connection, after the startup checks."""


async def _start_sysadmin_api() -> None:
    app = SysadminApiRunner().create_app()
    async with app.router.lifespan_context(app):
        pass


@pytest.mark.asyncio
async def test_a_role_new_tenants_are_not_seeded_with_stops_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIHUB_CREATE_DEFAULT_ROLES", "true")
    monkeypatch.setenv(_SETTING, "AIHubTenantUsr")

    with (
        patch(f"{_RUNNER}.connect") as connect,
        pytest.raises(RuntimeError, match=rf"{_SETTING}.*\['AIHubTenantUsr'\]"),
    ):
        await _start_sysadmin_api()

    connect.assert_not_called()


@pytest.mark.asyncio
async def test_the_default_setting_lets_the_start_continue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIHUB_CREATE_DEFAULT_ROLES", "true")
    monkeypatch.delenv(_SETTING, raising=False)

    with patch(f"{_RUNNER}.connect", side_effect=ReachedMongoConnect), pytest.raises(ReachedMongoConnect):
        await _start_sysadmin_api()


@pytest.mark.asyncio
async def test_is_not_checked_while_default_roles_are_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing is stored while default roles are off, so any value is harmless."""
    monkeypatch.setenv("AIHUB_CREATE_DEFAULT_ROLES", "false")
    monkeypatch.setenv(_SETTING, "AIHubTenantUsr")

    with patch(f"{_RUNNER}.connect", side_effect=ReachedMongoConnect), pytest.raises(ReachedMongoConnect):
        await _start_sysadmin_api()
