"""The startup migration that gives knowledge admin roles seeded before the create-database guard its root rule."""

import pytest
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity

from swiss_ai_hub.api.runners.lifetime.knowledge_root_rule_migration import KnowledgeRootRuleMigration

pytestmark = pytest.mark.beanie

_SEEDED_BEFORE_ROOT = ["aihub.admin.agent.>", "aihub.admin.knowledge.>"]
_ROLE_NAME = "AIHubKnowledgeAdmin"


async def _seed(tenant_id: str, *rules: str) -> None:
    await RoleEntity.create_tenant_role(_ROLE_NAME, "desc", list(rules), tenant_id)


async def _rules(tenant_id: str) -> list[str]:
    return (await RoleEntity.get_role(_ROLE_NAME, tenant_id)).access_rules


async def test_adds_the_root_to_roles_still_as_seeded_in_every_tenant():
    await _seed("default", *_SEEDED_BEFORE_ROOT)
    await _seed("admin", *reversed(_SEEDED_BEFORE_ROOT))

    migrated = await KnowledgeRootRuleMigration.run()

    assert await _rules("default") == [*_SEEDED_BEFORE_ROOT, "aihub.admin.knowledge"]
    assert await _rules("admin") == [*reversed(_SEEDED_BEFORE_ROOT), "aihub.admin.knowledge"]
    assert sorted(migrated) == ["role AIHubKnowledgeAdmin (admin)", "role AIHubKnowledgeAdmin (default)"]


async def test_a_seeded_role_whose_root_was_removed_gets_it_back_until_the_migration_is_deleted():
    """Known limitation, kept visible on purpose: without the root, such a role is exactly the old seeded state.

    Removing the root from a role seeded before v0.321.0 cannot be told apart from never having had it, so the
    migration adds it again at every start. That is why it lives for one release only.
    """
    await _seed("default", *_SEEDED_BEFORE_ROOT)

    await KnowledgeRootRuleMigration.run()

    assert await _rules("default") == [*_SEEDED_BEFORE_ROOT, "aihub.admin.knowledge"]


async def test_only_knowledge_admin_roles_are_touched():
    await RoleEntity.create_tenant_role("Other", "desc", list(_SEEDED_BEFORE_ROOT), "default")

    assert await KnowledgeRootRuleMigration.run() == []
    assert (await RoleEntity.get_role("Other", "default")).access_rules == _SEEDED_BEFORE_ROOT


@pytest.mark.parametrize(
    "rules",
    [
        pytest.param(["aihub.admin.knowledge.>"], id="root-removed-on-purpose"),
        pytest.param([*_SEEDED_BEFORE_ROOT, "aihub.admin.service.>"], id="seeded-role-extended-by-an-admin"),
        pytest.param(
            ["aihub.admin.knowledge.handbook", "aihub.admin.knowledge.handbook.>"], id="narrowed-to-one-database"
        ),
        pytest.param([*_SEEDED_BEFORE_ROOT, "aihub.admin.knowledge"], id="already-has-the-root"),
    ],
)
async def test_leaves_a_role_an_admin_has_edited_alone(rules: list[str]):
    """aihub-core-private#401: this runs on every start, so it must never put back a rule an admin removed."""
    await _seed("default", *rules)

    migrated = await KnowledgeRootRuleMigration.run()

    assert await _rules("default") == rules
    assert migrated == []
