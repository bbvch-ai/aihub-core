"""Every live collection has exactly one OpenWebUI knowledge entry, readable by the role groups that may read the
collection in our system, and nothing else we created survives a sync."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from scim2_models import Group

from swiss_ai_hub.core.auth.realm_roles import SYS_ADMIN_OPENWEBUI_ACCESS_RULES, SYS_ADMIN_ROLE
from swiss_ai_hub.core.infrastructure.openwebui.openwebui_knowledge_sync import OpenWebuiKnowledgeSync

MODULE = "swiss_ai_hub.core.infrastructure.openwebui.openwebui_knowledge_sync"
HR_GROUP = Group(id="g-hr", display_name="aihub:acme:HR")
SALES_GROUP = Group(id="g-sales", display_name="aihub:acme:Sales")
TENANT_RULES = {"acme": ["aihub.user.knowledge.>"]}
ROLE_RULES = {
    ("acme", "HR"): ["aihub.user.knowledge.hr.policies"],
    ("acme", "Sales"): ["aihub.user.knowledge.hr.reports"],
}
POLICIES = ("hr", "policies")
HR_READ = [{"principal_type": "group", "principal_id": "g-hr", "permission": "read"}]


def _entry(openwebui_id: str, database: str, namespace: str) -> MagicMock:
    return MagicMock(openwebui_id=openwebui_id, database=database, namespace=namespace)


def _client(existing: list[dict]) -> MagicMock:
    client = MagicMock()
    client.list_own_knowledge = AsyncMock(return_value=existing)
    client.create_knowledge = AsyncMock(return_value={"id": "new-id"})
    client.update_knowledge = AsyncMock()
    client.update_knowledge_access = AsyncMock()
    client.delete_knowledge = AsyncMock()
    return client


async def _sync(listing: dict, entries: list[MagicMock], existing: list[dict]) -> tuple[MagicMock, MagicMock]:
    client = _client(existing)
    with (
        patch.object(OpenWebuiKnowledgeSync, "listing", return_value=listing),
        patch(f"{MODULE}.OpenWebuiKnowledgeEntryEntity", new_callable=AsyncMock) as entity,
    ):
        entity.all_entries.return_value = entries
        await OpenWebuiKnowledgeSync(client, "en").sync(MagicMock(), [HR_GROUP, SALES_GROUP], TENANT_RULES, ROLE_RULES)
    return client, entity


@pytest.mark.asyncio
async def test_a_new_collection_gets_an_entry_readable_by_the_groups_that_may_read_it():
    client, entity = await _sync({POLICIES: ("HR / Policies", "Company policies")}, [], [])

    client.create_knowledge.assert_awaited_once()
    _, name, description, grants = client.create_knowledge.await_args.args
    assert (name, description) == ("HR / Policies", "Company policies")
    assert [grant.principal_id for grant in grants] == ["g-hr"]
    recorded_id, reference = entity.record.call_args.args
    assert (recorded_id, reference.database, reference.namespace) == ("new-id", "hr", "policies")


@pytest.mark.asyncio
async def test_an_unchanged_entry_is_left_alone():
    existing = [{"id": "k1", "name": "HR / Policies", "description": "", "access_grants": HR_READ}]

    client, _ = await _sync({POLICIES: ("HR / Policies", "")}, [_entry("k1", *POLICIES)], existing)

    client.create_knowledge.assert_not_awaited()
    client.update_knowledge.assert_not_awaited()
    client.update_knowledge_access.assert_not_awaited()
    client.delete_knowledge.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_renamed_collection_renames_its_entry_and_leaves_its_access_alone():
    existing = [{"id": "k1", "name": "HR / Old name", "description": "", "access_grants": HR_READ}]

    client, _ = await _sync({POLICIES: ("HR / Policies", "New text")}, [_entry("k1", *POLICIES)], existing)

    assert client.update_knowledge.await_args.args[1:] == ("k1", "HR / Policies", "New text")
    client.update_knowledge_access.assert_not_awaited()


@pytest.mark.asyncio
async def test_changed_access_goes_to_the_access_endpoint_without_renaming():
    """OpenWebUI 0.12.4 dropped grants from the regular update, which also re-embeds the entry's name."""
    existing = [{"id": "k1", "name": "HR / Policies", "description": "", "access_grants": []}]

    client, _ = await _sync({POLICIES: ("HR / Policies", "")}, [_entry("k1", *POLICIES)], existing)

    _, knowledge_id, grants = client.update_knowledge_access.await_args.args
    assert (knowledge_id, [grant.principal_id for grant in grants]) == ("k1", ["g-hr"])
    client.update_knowledge.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_group_that_lost_access_is_dropped_from_the_grants():
    sales_read = [{"principal_type": "group", "principal_id": "g-sales", "permission": "read"}]
    existing = [{"id": "k1", "name": "HR / Policies", "description": "", "access_grants": HR_READ + sales_read}]

    client, _ = await _sync({POLICIES: ("HR / Policies", "")}, [_entry("k1", *POLICIES)], existing)

    _, _, grants = client.update_knowledge_access.await_args.args
    assert [grant.principal_id for grant in grants] == ["g-hr"]


@pytest.mark.asyncio
async def test_an_entry_deleted_in_openwebui_is_created_again():
    client, _ = await _sync({POLICIES: ("HR / Policies", "")}, [_entry("k1", *POLICIES)], [])

    client.create_knowledge.assert_awaited_once()


@pytest.mark.asyncio
async def test_the_entry_of_a_deleted_collection_is_removed():
    existing = [{"id": "k1", "name": "HR / Policies", "description": "", "access_grants": HR_READ}]

    client, entity = await _sync({}, [_entry("k1", *POLICIES)], existing)

    client.delete_knowledge.assert_awaited_once()
    assert client.delete_knowledge.await_args.args[1] == "k1"
    entity.forget.assert_called_once_with("k1")


@pytest.mark.asyncio
async def test_the_entry_of_a_deleted_collection_is_removed_even_when_creating_another_fails():
    existing = [{"id": "k1", "name": "HR / Policies", "description": "", "access_grants": HR_READ}]
    client = _client(existing)
    client.create_knowledge = AsyncMock(side_effect=RuntimeError("OpenWebUI rejected the entry"))
    knowledge_sync = OpenWebuiKnowledgeSync(client, "en")
    http = MagicMock()

    with (
        patch.object(OpenWebuiKnowledgeSync, "listing", return_value={("hr", "reports"): ("HR / Reports", "")}),
        patch(f"{MODULE}.OpenWebuiKnowledgeEntryEntity", new_callable=AsyncMock) as entity,
    ):
        entity.all_entries.return_value = [_entry("k1", *POLICIES)]
        with pytest.raises(RuntimeError):
            await knowledge_sync.sync(http, [HR_GROUP], TENANT_RULES, ROLE_RULES)

    assert client.delete_knowledge.await_args.args[1] == "k1"
    entity.forget.assert_called_once_with("k1")


@pytest.mark.asyncio
async def test_an_entry_we_created_but_never_recorded_is_removed():
    existing = [{"id": "orphan", "name": "HR / Policies", "description": "", "access_grants": []}]

    client, _ = await _sync({}, [], existing)

    assert client.delete_knowledge.await_args.args[1] == "orphan"


@pytest.mark.asyncio
async def test_the_sys_admin_group_may_reference_every_collection_its_tenant_allows():
    sys_admin_group = Group(id="g-sys", display_name=f"aihub:acme:{SYS_ADMIN_ROLE}")
    role_rules = ROLE_RULES | {("acme", SYS_ADMIN_ROLE): SYS_ADMIN_OPENWEBUI_ACCESS_RULES}
    client = _client([])
    with (
        patch.object(
            OpenWebuiKnowledgeSync,
            "listing",
            return_value={POLICIES: ("HR / Policies", "Company policies"), ("legal", "contracts"): ("Legal", "")},
        ),
        patch(f"{MODULE}.OpenWebuiKnowledgeEntryEntity", new_callable=AsyncMock) as entity,
    ):
        entity.all_entries.return_value = []
        await OpenWebuiKnowledgeSync(client, "en").sync(
            MagicMock(), [HR_GROUP, sys_admin_group], {"acme": ["aihub.user.knowledge.hr.>"]}, role_rules
        )

    grants_by_name = {
        call.args[1]: [g.principal_id for g in call.args[3]] for call in client.create_knowledge.await_args_list
    }
    assert grants_by_name == {"HR / Policies": ["g-hr", "g-sys"], "Legal": []}
