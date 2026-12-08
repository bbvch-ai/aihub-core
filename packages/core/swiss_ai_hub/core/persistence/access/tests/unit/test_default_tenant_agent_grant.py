"""Which ceilings get a default assistant, and which rules let the tenant and its demo role reach it."""

import re
from collections.abc import Generator

import pytest
from mongoengine import connect, disconnect

from swiss_ai_hub.core.auth.access.access_level import AccessLevel
from swiss_ai_hub.core.infrastructure.api.ai_hub_settings import AIHubSettings
from swiss_ai_hub.core.infrastructure.mongo.mongo_settings import MongoSettings
from swiss_ai_hub.core.persistence.access.default_tenant_agent_grant import DefaultTenantAgentGrant
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

AGENT_ID = "general-assistant-0123456789ab"
ADMIN_RULE = f"aihub.admin.agent.UniversalAgent.{AGENT_ID}"
USER_RULE = f"aihub.user.agent.UniversalAgent.{AGENT_ID}"


@pytest.mark.parametrize(
    ("ceiling", "level"),
    [
        (["aihub.admin.agent.UniversalAgent"], AccessLevel.ACCESS_ADMIN),
        (["aihub.admin.agent.>"], AccessLevel.ACCESS_ADMIN),
        (["aihub.admin.>"], AccessLevel.ACCESS_ADMIN),
        (["aihub.user.agent.UniversalAgent"], AccessLevel.ACCESS_USER),
        (["aihub.user.agent.>"], AccessLevel.ACCESS_USER),
        (["aihub.user.>"], AccessLevel.ACCESS_USER),
        ([], AccessLevel.ACCESS_DENIED),
        (["aihub.admin.agent.RAGAgent", "aihub.admin.service.>"], AccessLevel.ACCESS_DENIED),
        ([ADMIN_RULE], AccessLevel.ACCESS_DENIED),
        (["aihub.admin.agent.UniversalAgent.>"], AccessLevel.ACCESS_DENIED),
    ],
)
def test_the_ceiling_level_is_what_the_ceiling_grants_the_blueprint(ceiling: list[str], level: AccessLevel) -> None:
    assert DefaultTenantAgentGrant.ceiling_level(ceiling) == level


def test_a_new_agent_id_is_the_template_id_and_twelve_random_hex_digits() -> None:
    first, second = DefaultTenantAgentGrant.new_agent_id(), DefaultTenantAgentGrant.new_agent_id()

    assert re.fullmatch(r"general-assistant-[0-9a-f]{12}", first)
    assert first != second


class TestCeilingWithInstance:
    def test_an_admin_root_adds_the_admin_instance_rule(self) -> None:
        ceiling = ["aihub.admin.agent.UniversalAgent"]

        assert DefaultTenantAgentGrant.ceiling_with_instance(ceiling, AccessLevel.ACCESS_ADMIN, AGENT_ID) == [
            "aihub.admin.agent.UniversalAgent",
            ADMIN_RULE,
        ]

    def test_a_user_root_adds_the_user_instance_rule(self) -> None:
        ceiling = ["aihub.user.agent.UniversalAgent"]

        assert DefaultTenantAgentGrant.ceiling_with_instance(ceiling, AccessLevel.ACCESS_USER, AGENT_ID) == [
            "aihub.user.agent.UniversalAgent",
            USER_RULE,
        ]

    @pytest.mark.parametrize("ceiling", [["aihub.admin.>"], ["aihub.admin.agent.>"]])
    def test_a_ceiling_that_already_reaches_the_instance_is_unchanged(self, ceiling: list[str]) -> None:
        assert DefaultTenantAgentGrant.ceiling_with_instance(ceiling, AccessLevel.ACCESS_ADMIN, AGENT_ID) == ceiling

    def test_the_given_list_is_not_modified(self) -> None:
        ceiling = ["aihub.admin.agent.UniversalAgent"]

        DefaultTenantAgentGrant.ceiling_with_instance(ceiling, AccessLevel.ACCESS_ADMIN, AGENT_ID)

        assert ceiling == ["aihub.admin.agent.UniversalAgent"]


@pytest.fixture
def mongo() -> Generator[None]:
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
    )
    TenantMetadataEntity.objects.delete()
    RoleEntity.objects.delete()
    yield
    TenantMetadataEntity.objects.delete()
    RoleEntity.objects.delete()
    disconnect()


@pytest.mark.usefixtures("mongo")
class TestEnsureCeilingRule:
    def test_a_reachable_instance_is_left_alone(self) -> None:
        TenantMetadataEntity.create_tenant_metadata(
            "t1", "T1", access_rules=["aihub.admin.agent.UniversalAgent", ADMIN_RULE]
        )

        assert DefaultTenantAgentGrant.ensure_ceiling_rule("t1", AGENT_ID) is True

        assert TenantMetadataEntity.get_metadata_by_tenant_id("t1").access_rules == [
            "aihub.admin.agent.UniversalAgent",
            ADMIN_RULE,
        ]

    def test_a_removed_instance_rule_is_added_back_while_the_blueprint_is_granted(self) -> None:
        TenantMetadataEntity.create_tenant_metadata("t1", "T1", access_rules=["aihub.user.agent.UniversalAgent"])

        assert DefaultTenantAgentGrant.ensure_ceiling_rule("t1", AGENT_ID) is True

        assert TenantMetadataEntity.get_metadata_by_tenant_id("t1").access_rules == [
            "aihub.user.agent.UniversalAgent",
            USER_RULE,
        ]

    def test_a_withdrawn_blueprint_is_reported_and_nothing_is_added(self) -> None:
        TenantMetadataEntity.create_tenant_metadata("t1", "T1", access_rules=["aihub.admin.agent.RAGAgent"])

        assert DefaultTenantAgentGrant.ensure_ceiling_rule("t1", AGENT_ID) is False

        assert TenantMetadataEntity.get_metadata_by_tenant_id("t1").access_rules == ["aihub.admin.agent.RAGAgent"]

    def test_a_deleted_tenant_is_reported(self) -> None:
        assert DefaultTenantAgentGrant.ensure_ceiling_rule("gone", AGENT_ID) is False


@pytest.mark.usefixtures("mongo")
class TestEnsureRoleRule:
    def test_the_demo_role_gets_the_user_instance_rule(self) -> None:
        RoleEntity.create_tenant_role("AIHubTenantUser", "demo", ["aihub.user.service.agent"], "t1")

        assert DefaultTenantAgentGrant.ensure_role_rule("t1", AGENT_ID) is True

        assert RoleEntity.objects.get(name="AIHubTenantUser", tenant_id="t1").access_rules == [
            "aihub.user.service.agent",
            USER_RULE,
        ]

    def test_a_tenant_without_the_demo_role_is_reported(self) -> None:
        RoleEntity.create_tenant_role("AIHubUser", "user", ["aihub.user.>"], "t1")

        assert DefaultTenantAgentGrant.ensure_role_rule("t1", AGENT_ID) is False
        assert RoleEntity.objects.get(name="AIHubUser", tenant_id="t1").access_rules == ["aihub.user.>"]
