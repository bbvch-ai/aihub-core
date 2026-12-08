"""RoleEntity.grant_access_rule: idempotent, saved so the access hook fires, and False for a missing role."""

from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from mongoengine import connect, disconnect, signals

from swiss_ai_hub.core.infrastructure.api.ai_hub_settings import AIHubSettings
from swiss_ai_hub.core.infrastructure.mongo.mongo_settings import MongoSettings
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity

RULE = "aihub.user.agent.UniversalAgent.general-assistant-0123456789ab"


@pytest.fixture(autouse=True)
def clean_roles() -> Generator[None]:
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
    )
    RoleEntity.objects.delete()
    yield
    RoleEntity.objects.delete()
    disconnect()


def test_the_rule_is_added_once() -> None:
    RoleEntity.create_tenant_role("AIHubTenantUser", "demo", ["aihub.user.service.openai"], "t1")

    assert RoleEntity.grant_access_rule("AIHubTenantUser", "t1", RULE) is True
    assert RoleEntity.grant_access_rule("AIHubTenantUser", "t1", RULE) is True

    assert RoleEntity.objects.get(name="AIHubTenantUser", tenant_id="t1").access_rules == [
        "aihub.user.service.openai",
        RULE,
    ]


def test_a_missing_role_is_reported_and_not_created() -> None:
    RoleEntity.create_tenant_role("AIHubTenantUser", "demo", [], "other")

    assert RoleEntity.grant_access_rule("AIHubTenantUser", "t1", RULE) is False

    assert RoleEntity.objects(tenant_id="t1").count() == 0
    assert RoleEntity.objects.get(tenant_id="other").access_rules == []


def test_adding_the_rule_saves_the_role_so_access_subscribers_hear_of_it() -> None:
    RoleEntity.create_tenant_role("AIHubTenantUser", "demo", [], "t1")
    receiver = MagicMock()
    signals.post_save.connect(receiver, sender=RoleEntity)
    try:
        RoleEntity.grant_access_rule("AIHubTenantUser", "t1", RULE)
        RoleEntity.grant_access_rule("AIHubTenantUser", "t1", RULE)
    finally:
        signals.post_save.disconnect(receiver, sender=RoleEntity)

    receiver.assert_called_once()
