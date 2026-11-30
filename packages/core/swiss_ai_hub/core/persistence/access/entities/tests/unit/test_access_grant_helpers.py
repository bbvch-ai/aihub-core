from collections.abc import Generator

import pytest
from mongoengine import connect, disconnect

from swiss_ai_hub.core.infrastructure.api.ai_hub_settings import AIHubSettings
from swiss_ai_hub.core.infrastructure.mongo.mongo_settings import MongoSettings
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity
from swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity import UserTenantRoleEntity


@pytest.fixture
def mongo_connection() -> Generator[None]:
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
    )
    yield
    disconnect()


@pytest.fixture(autouse=True)
def clean_collections(mongo_connection: None) -> Generator[None]:
    TenantMetadataEntity.objects.delete()
    RoleEntity.objects.delete()
    UserTenantRoleEntity.objects.delete()
    yield
    TenantMetadataEntity.objects.delete()
    RoleEntity.objects.delete()
    UserTenantRoleEntity.objects.delete()


class TestGrantAccessRule:
    def test_appends_rule(self) -> None:
        TenantMetadataEntity.create_tenant_metadata("t1", "Tenant 1", access_rules=["aihub.admin.agent.MyAgent"])

        TenantMetadataEntity.grant_access_rule("t1", "aihub.admin.agent.MyAgent.inst1")

        tenant = TenantMetadataEntity.get_metadata_by_tenant_id("t1")
        assert "aihub.admin.agent.MyAgent.inst1" in tenant.access_rules

    def test_is_idempotent(self) -> None:
        TenantMetadataEntity.create_tenant_metadata("t1", "Tenant 1", access_rules=["aihub.admin.agent.MyAgent.inst1"])

        TenantMetadataEntity.grant_access_rule("t1", "aihub.admin.agent.MyAgent.inst1")

        tenant = TenantMetadataEntity.get_metadata_by_tenant_id("t1")
        assert tenant.access_rules.count("aihub.admin.agent.MyAgent.inst1") == 1

    def test_raises_when_tenant_metadata_missing(self) -> None:
        with pytest.raises(ValueError):
            TenantMetadataEntity.grant_access_rule("missing", "aihub.admin.agent.MyAgent.inst1")


class TestRevokeAccessRuleFromAllTenants:
    def test_removes_rule_from_every_tenant(self) -> None:
        rule = "aihub.admin.agent.MyAgent.inst1"
        TenantMetadataEntity.create_tenant_metadata("t1", "Tenant 1", access_rules=[rule, "aihub.admin.agent.MyAgent"])
        TenantMetadataEntity.create_tenant_metadata("t2", "Tenant 2", access_rules=[rule])
        TenantMetadataEntity.create_tenant_metadata("t3", "Tenant 3", access_rules=["aihub.admin.>"])

        TenantMetadataEntity.revoke_access_rule_from_all_tenants([rule])

        assert TenantMetadataEntity.get_metadata_by_tenant_id("t1").access_rules == ["aihub.admin.agent.MyAgent"]
        assert TenantMetadataEntity.get_metadata_by_tenant_id("t2").access_rules == []
        assert TenantMetadataEntity.get_metadata_by_tenant_id("t3").access_rules == ["aihub.admin.>"]

    def test_is_noop_when_no_tenant_holds_the_rule(self) -> None:
        TenantMetadataEntity.create_tenant_metadata("t1", "Tenant 1", access_rules=["aihub.admin.>"])

        TenantMetadataEntity.revoke_access_rule_from_all_tenants(["aihub.admin.agent.Gone.gone"])

        assert TenantMetadataEntity.get_metadata_by_tenant_id("t1").access_rules == ["aihub.admin.>"]


class TestDeleteRoleFromAllTenants:
    def test_deletes_role_and_unassigns_users(self) -> None:
        role_name = "agent-MyAgent-inst1-admin"
        RoleEntity.create_tenant_role(role_name, "desc", ["aihub.admin.agent.MyAgent.inst1"], "t1")
        RoleEntity.create_tenant_role(role_name, "desc", ["aihub.admin.agent.MyAgent.inst1"], "t2")
        UserTenantRoleEntity.create_or_update("user1", "t1", [role_name], validate_roles=False)

        removed = RoleEntity.delete_role_from_all_tenants(role_name)

        assert removed == 2
        assert RoleEntity.objects(name=role_name).count() == 0
        assert UserTenantRoleEntity.get_roles_for_user_in_tenant("user1", "t1") == []

    def test_returns_zero_when_role_absent(self) -> None:
        assert RoleEntity.delete_role_from_all_tenants("agent-Gone-gone-admin") == 0


class TestRevokeAccessRulesUnderFromAllRoles:
    def test_removes_the_resource_and_its_subtree_from_every_role(self) -> None:
        RoleEntity.create_tenant_role(
            "Readers",
            "desc",
            [
                "aihub.user.knowledge.kb_a11",
                "aihub.user.knowledge.kb_a11.>",
                "aihub.user.knowledge.kb_a11.*",
                "aihub.admin.knowledge.kb_a11.reports",
                "aihub.user.agent.MyAgent",
            ],
            "t1",
        )
        RoleEntity.create_tenant_role("Editors", "desc", ["aihub.admin.knowledge.kb_a11"], "t2")

        changed = RoleEntity.revoke_access_rules_under_from_all_roles(
            ["aihub.user.knowledge.kb_a11", "aihub.admin.knowledge.kb_a11"]
        )

        assert changed == 2
        assert RoleEntity.objects.get(name="Readers", tenant_id="t1").access_rules == ["aihub.user.agent.MyAgent"]
        assert RoleEntity.objects.get(name="Editors", tenant_id="t2").access_rules == []

    def test_keeps_rules_of_a_database_sharing_the_name_prefix_and_wildcards(self) -> None:
        kept = ["aihub.user.knowledge.kb_a1", "aihub.user.knowledge.kb_a111.>", "aihub.user.knowledge.>"]
        RoleEntity.create_tenant_role("Readers", "desc", kept, "t1")

        changed = RoleEntity.revoke_access_rules_under_from_all_roles(["aihub.user.knowledge.kb_a11"])

        assert changed == 0
        assert RoleEntity.objects.get(name="Readers", tenant_id="t1").access_rules == kept

    def test_a_role_that_fails_to_save_does_not_stop_the_others(self) -> None:
        rule = "aihub.user.knowledge.kb_a11"
        RoleEntity.create_tenant_role("Broken", "desc", [rule], "t1")
        RoleEntity.create_tenant_role("Readers", "desc", [rule], "t2")
        RoleEntity.objects(name="Broken").update(unset__description=True)

        changed = RoleEntity.revoke_access_rules_under_from_all_roles([rule])

        assert changed == 1
        assert RoleEntity.objects.get(name="Readers", tenant_id="t2").access_rules == []
        assert RoleEntity.objects.get(name="Broken", tenant_id="t1").access_rules == [rule]

    def test_is_noop_for_an_empty_rule_list(self) -> None:
        RoleEntity.create_tenant_role("Readers", "desc", ["aihub.user.knowledge.kb_a11"], "t1")

        assert RoleEntity.revoke_access_rules_under_from_all_roles([]) == 0
        assert RoleEntity.objects.get(name="Readers", tenant_id="t1").access_rules == ["aihub.user.knowledge.kb_a11"]
