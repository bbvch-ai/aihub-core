"""Startup refuses to run when a configured signup role does not exist in the startup tenant."""

from unittest.mock import Mock, patch

import pytest
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

from swiss_ai_hub.api.runners.lifetime.initialize_db import _validate_signup_roles


@pytest.fixture(autouse=True)
def _no_signup_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The repo `.env` can reach the process through pymilvus' dotenv loading; the code defaults are under test."""
    monkeypatch.delenv("AIHUB_USER_SIGNUP_REGULAR_USER_ROLES", raising=False)
    monkeypatch.delenv("AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES", raising=False)


async def _validate_with_stored_roles(stored: list[str]) -> None:
    def existing(role_names: list[str], tenant_id: str) -> list[str]:
        assert tenant_id == "startup"
        return [name for name in role_names if name in stored]

    with (
        patch.object(TenantMetadataEntity, "get_startup_tenant_metadata", return_value=Mock(id="startup")),
        patch.object(RoleEntity, "filter_existing_roles", side_effect=existing),
    ):
        await _validate_signup_roles()


class TestValidateSignupRoles:
    @pytest.mark.asyncio
    async def test_passes_when_every_default_signup_role_exists(self):
        await _validate_with_stored_roles(["AIHubAdmin", "AIHubUser", "AIHubModelUser"])

    @pytest.mark.asyncio
    async def test_names_the_missing_model_user_role(self):
        with pytest.raises(RuntimeError, match="AIHubModelUser"):
            await _validate_with_stored_roles(["AIHubAdmin", "AIHubUser"])
