"""Seeding the default roles, which runs on every API start and on every tenant provisioning push."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.infrastructure import UserSignupSettings
from swiss_ai_hub.core.persistence import DefaultTenantAgentGrant
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

from swiss_ai_hub.api.runners.lifetime.default_role_definition import DefaultRoleDefinition
from swiss_ai_hub.api.runners.lifetime.initialize_db import (
    _DEFAULT_ROLE_DEFINITIONS,
    initialize_default_roles_for_tenant,
    initialize_startup_tenant,
)

TENANT = "tenant-1"
_MODULE = "swiss_ai_hub.api.runners.lifetime.initialize_db"


def _role(access_rules: list[str]) -> MagicMock:
    return MagicMock(access_rules=list(access_rules))


def _all_default_roles_stored() -> dict[str, MagicMock]:
    return {definition.name: _role(definition.access_rules) for definition in _DEFAULT_ROLE_DEFINITIONS}


@contextmanager
def _stored(roles: dict[str, MagicMock], *, create_default_roles: bool = True) -> Iterator[Mock]:
    """Serves ``roles`` by name as the tenant's stored roles and yields the patched ``create_tenant_role``."""

    def objects(name: str, tenant_id: str) -> Mock:
        assert tenant_id == TENANT
        return Mock(first=Mock(return_value=roles.get(name)))

    with (
        patch(f"{_MODULE}.AIHubSettings", return_value=Mock(CREATE_DEFAULT_ROLES=create_default_roles)),
        patch.object(RoleEntity, "objects", side_effect=objects),
        patch.object(RoleEntity, "create_tenant_role") as create_tenant_role,
    ):
        yield create_tenant_role


class TestInitializeDefaultRolesForTenant:
    @pytest.mark.asyncio
    async def test_a_narrowed_user_role_keeps_its_rules(self):
        """aihub-core-private#401: a restart put `aihub.user.>` back on an `AIHubUser` an admin had narrowed."""
        roles = _all_default_roles_stored()
        narrowed = ["aihub.user.service.>", "aihub.user.agent.RAGAgent.hr-assistant"]
        roles["AIHubUser"] = _role(narrowed)

        with _stored(roles) as create_tenant_role:
            await initialize_default_roles_for_tenant(TENANT)

        assert roles["AIHubUser"].access_rules == narrowed
        roles["AIHubUser"].save.assert_not_called()
        create_tenant_role.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_stored_default_role_is_written(self):
        """Seeding never edits a stored role, not even one missing a rule its definition has."""
        roles = _all_default_roles_stored()
        roles["AIHubKnowledgeAdmin"] = _role(["aihub.admin.knowledge.>"])

        with _stored(roles):
            await initialize_default_roles_for_tenant(TENANT)

        assert roles["AIHubKnowledgeAdmin"].access_rules == ["aihub.admin.knowledge.>"]
        for role in roles.values():
            role.save.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_missing_default_role_is_created_with_its_definition(self):
        roles = _all_default_roles_stored()
        del roles["AIHubKnowledgeUser"]

        with _stored(roles) as create_tenant_role:
            await initialize_default_roles_for_tenant(TENANT)

        create_tenant_role.assert_called_once_with(
            name="AIHubKnowledgeUser",
            description="Grants access to all knowledge databases but to nothing else",
            access_rules=["aihub.user.knowledge.>"],
            tenant_id=TENANT,
        )

    @pytest.mark.asyncio
    async def test_nothing_is_created_when_default_roles_are_turned_off(self):
        with _stored({}, create_default_roles=False) as create_tenant_role:
            await initialize_default_roles_for_tenant(TENANT)

        create_tenant_role.assert_not_called()


class TestKnowledgeAdminDefinition:
    def test_carries_both_the_root_and_the_wildcard_knowledge_rule(self):
        """The bare root guards create-database; the wildcard covers databases that exist."""
        definition = next(d for d in _DEFAULT_ROLE_DEFINITIONS if d.name == "AIHubKnowledgeAdmin")

        assert "aihub.admin.knowledge" in definition.access_rules
        assert "aihub.admin.knowledge.>" in definition.access_rules

    def test_is_scoped_to_knowledge_like_the_other_scoped_roles(self):
        """Admin over every agent used to ride along; a knowledge admin is a knowledge admin only."""
        definition = next(d for d in _DEFAULT_ROLE_DEFINITIONS if d.name == "AIHubKnowledgeAdmin")

        assert all(rule.startswith("aihub.admin.knowledge") for rule in definition.access_rules)

    def test_has_a_user_counterpart_like_agents_and_processes(self):
        definition = next(d for d in _DEFAULT_ROLE_DEFINITIONS if d.name == "AIHubKnowledgeUser")

        assert definition.access_rules == ["aihub.user.knowledge.>"]


TENANT_USER_RULES = {
    "aihub.user.service.openai",
    "aihub.user.service.file",
    "aihub.user.service.myaccount",
    "aihub.user.service.notification",
    "aihub.user.service.suite",
    "aihub.user.service.event",
    "aihub.user.service.agent",
    "aihub.user.service.thread",
    "aihub.user.service.knowledge",
    "aihub.user.service.userknowledge",
    "aihub.user.service.usermemory",
    "aihub.user.memory.user",
    "aihub.user.model.embedding.bge-m3",
    "aihub.user.model.image-generation.flux",
    "aihub.user.model.reranker.bge",
    "aihub.user.model.text-generation.Kimi-K2_6",
    "aihub.user.model.text-generation.Ministral-3-14B-Instruct-2512",
    "aihub.user.model.text-generation.Qwen3_5-122B-A10B-FP8",
    "aihub.user.model.text-generation.gemma-4-31B-it",
    "aihub.user.model.transcription.whisper-large-v3",
}

# The model names as LiteLLM lists them on the non-GPU rosters, which the literal rules must match.
LITELLM_MODEL_NAMES = [
    "embedding/bge-m3",
    "image-generation/flux",
    "reranker/bge",
    "text-generation/Kimi-K2.6",
    "text-generation/Ministral-3-14B-Instruct-2512",
    "text-generation/Qwen3.5-122B-A10B-FP8",
    "text-generation/gemma-4-31B-it",
    "transcription/whisper-large-v3",
]


def _definition(name: str) -> DefaultRoleDefinition:
    return next(definition for definition in _DEFAULT_ROLE_DEFINITIONS if definition.name == name)


class TestTenantUserDefinition:
    def test_grants_the_chat_services_panels_memories_and_named_models(self):
        rules = _definition("AIHubTenantUser").access_rules

        assert len(rules) == 20
        assert set(rules) == TENANT_USER_RULES

    def test_every_rule_is_a_valid_user_rule(self):
        assert all(
            AccessChecker.validate_user_access_rule(rule) for rule in _definition("AIHubTenantUser").access_rules
        )

    @pytest.mark.parametrize("litellm_name", LITELLM_MODEL_NAMES)
    def test_each_model_rule_is_the_rule_its_litellm_name_is_checked_against(self, litellm_name: str):
        """Seeding stores rules as written, so a rule spelled with the dot LiteLLM uses would match no model."""
        capability, _, name = litellm_name.partition("/")

        assert AccessChecker.model_user_rule(capability, name) in _definition("AIHubTenantUser").access_rules

    def test_names_no_assistant_knowledge_database_or_process(self):
        """The tenant's default assistant is granted per tenant when it is created; everything else by an admin."""
        rules = _definition("AIHubTenantUser").access_rules

        assert not [
            rule
            for rule in rules
            if rule.startswith(("aihub.user.agent.", "aihub.user.knowledge.", "aihub.user.process."))
        ]


class TestRetiredModelUserRole:
    def test_is_no_longer_seeded(self):
        assert "AIHubModelUser" not in {definition.name for definition in _DEFAULT_ROLE_DEFINITIONS}


class TestUnchangedRoles:
    def test_the_unrestricted_user_role_still_grants_everything_at_user_level(self):
        assert _definition("AIHubUser").access_rules == ["aihub.user.>"]

    def test_the_first_member_of_a_tenant_still_becomes_its_admin(self):
        assert UserSignupSettings.model_fields["FIRST_ADMIN_USER_ROLES"].default == "AIHubAdmin,AIHubUser"


class TestSeedingANewTenant:
    @pytest.mark.asyncio
    async def test_creates_the_demo_role_with_its_definition(self):
        with _stored({}) as create_tenant_role:
            await initialize_default_roles_for_tenant(TENANT)

        definition = _definition("AIHubTenantUser")
        create_tenant_role.assert_any_call(
            name="AIHubTenantUser",
            description=definition.description,
            access_rules=definition.access_rules,
            tenant_id=TENANT,
        )
        assert "AIHubModelUser" not in {call.kwargs["name"] for call in create_tenant_role.call_args_list}


_STORED_AGENT_ID = "general-assistant-5703eda5a11e"


@contextmanager
def _first_boot(access_rules: list[str], stored_agent_id: str | None) -> Iterator[tuple[Mock, Mock]]:
    """A first boot of the startup tenant with the given ceiling; yields the metadata write and the role grant."""
    startup_settings = Mock(ID="startup", NAME="Startup", DESCRIPTION="", access_rules_list=access_rules)
    stored = Mock(id="startup", default_agent_id=stored_agent_id)
    with (
        patch(f"{_MODULE}.StartupTenantSettings", return_value=startup_settings),
        patch(f"{_MODULE}.initialize_default_roles_for_tenant", new=AsyncMock()),
        patch.object(KeycloakAdminService, "create_tenant_group", new=AsyncMock()),
        patch.object(KeycloakAdminService, "get_all_users", new=AsyncMock(return_value=[])),
        patch.object(KeycloakAdminService, "assign_superuser_to_tenant", new=AsyncMock()),
        patch.object(TenantMetadataEntity, "get_startup_tenant_metadata", return_value=None),
        patch.object(
            TenantMetadataEntity, "ensure_startup_tenant_metadata_exists", new=MagicMock(return_value=stored)
        ) as ensure_exists,
        patch.object(DefaultTenantAgentGrant, "ensure_role_rule") as ensure_role_rule,
    ):
        yield ensure_exists, ensure_role_rule


class TestTheStartupTenantsDefaultAssistant:
    @pytest.mark.asyncio
    async def test_a_ceiling_granting_universal_agent_names_one_and_the_demo_role_gets_the_stored_one(self):
        with _first_boot(["aihub.admin.agent.UniversalAgent"], _STORED_AGENT_ID) as (ensure_exists, ensure_role_rule):
            await initialize_startup_tenant()

        agent_id = ensure_exists.call_args.kwargs["default_agent_id"]
        assert re.fullmatch(r"general-assistant-[0-9a-f]{12}", agent_id)
        assert ensure_exists.call_args.kwargs["access_rules"] == [
            "aihub.admin.agent.UniversalAgent",
            f"aihub.admin.agent.UniversalAgent.{agent_id}",
        ]
        # The stored row's id, not this process's: another replica may have stored the startup tenant first.
        ensure_role_rule.assert_called_once_with("startup", _STORED_AGENT_ID)

    @pytest.mark.asyncio
    async def test_a_ceiling_without_universal_agent_names_none(self):
        with _first_boot(["aihub.admin.agent.RAGAgent"], None) as (ensure_exists, ensure_role_rule):
            await initialize_startup_tenant()

        assert ensure_exists.call_args.kwargs["default_agent_id"] is None
        assert ensure_exists.call_args.kwargs["access_rules"] == ["aihub.admin.agent.RAGAgent"]
        ensure_role_rule.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_later_boot_leaves_an_existing_startup_tenant_without_one(self):
        """No backfill: a startup tenant created before this release keeps its ceiling and roles as they are."""
        existing = Mock(id="startup", default_agent_id=None)
        with (
            patch.object(TenantMetadataEntity, "get_startup_tenant_metadata", return_value=existing),
            patch(f"{_MODULE}.initialize_default_roles_for_tenant", new=AsyncMock()),
            patch.object(TenantMetadataEntity, "ensure_startup_tenant_metadata_exists") as ensure_exists,
            patch.object(DefaultTenantAgentGrant, "ensure_role_rule") as ensure_role_rule,
        ):
            assert await initialize_startup_tenant() is existing

        ensure_exists.assert_not_called()
        ensure_role_rule.assert_not_called()
