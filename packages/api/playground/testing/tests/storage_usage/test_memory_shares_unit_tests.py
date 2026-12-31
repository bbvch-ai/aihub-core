from unittest.mock import MagicMock, patch

import pytest
from swiss_ai_hub.core.persistence import UserTenantRoleEntity

from swiss_ai_hub.api.storage_usage import MemoryShares

MEMBERSHIPS = {"alice": ["acme"], "bob": ["acme", "globex"], "carol": []}


def _organization_memory(tenant_id: str) -> dict[str, str]:
    return {"_type": "organization_memory", "_tenant_id": tenant_id, "user_id": tenant_id}


def _user_memory(user_id: str) -> dict[str, str]:
    return {"_type": "user_memory", "_user_id": user_id, "user_id": user_id}


@pytest.fixture
def memberships():
    with patch.object(
        UserTenantRoleEntity, "get_tenant_ids_for_user", side_effect=lambda user_id: MEMBERSHIPS[user_id]
    ) as lookup:
        yield lookup


def test_should_book_organization_memories_to_their_tenant(memberships):
    rows = MemoryShares.compute([_organization_memory("acme"), _organization_memory("acme")])

    assert rows == {"acme": 2}


def test_should_book_user_memories_to_the_one_tenant_the_user_belongs_to(memberships):
    rows = MemoryShares.compute([_user_memory("alice"), _user_memory("alice"), _user_memory("alice")])

    assert rows == {"acme": 3}


def test_should_split_user_memories_equally_among_the_users_tenants(memberships):
    rows = MemoryShares.compute([_user_memory("bob"), _user_memory("bob"), _user_memory("bob")])

    assert rows == {"acme": 1.5, "globex": 1.5}


def test_should_book_memories_of_a_user_who_left_every_tenant_to_the_instance(memberships):
    rows = MemoryShares.compute([_user_memory("carol")])

    assert rows == {"instance": 1}


def test_should_look_up_each_users_tenants_once(memberships):
    MemoryShares.compute([_user_memory("bob")] * 5)

    memberships.assert_called_once_with("bob")


def test_should_book_as_many_rows_as_the_collection_holds(memberships):
    rows = MemoryShares.compute(
        [_organization_memory("globex"), _user_memory("alice"), _user_memory("bob"), _user_memory("carol")]
    )

    assert sum(rows.values()) == 4


def test_should_read_only_the_metadata_of_the_memories_collection(memberships):
    iterator = MagicMock()
    iterator.next.side_effect = [[{"metadata": _organization_memory("acme")}], [{"metadata": _user_memory("bob")}], []]
    milvus = MagicMock()
    milvus.has_collection.return_value = True
    milvus.query_iterator.return_value = iterator

    rows = MemoryShares.load(milvus)

    assert rows == {"acme": 1.5, "globex": 0.5}
    assert milvus.query_iterator.call_args.kwargs["output_fields"] == ["metadata"]
    iterator.close.assert_called_once()


def test_should_report_no_rows_when_the_memories_collection_does_not_exist(memberships):
    milvus = MagicMock()
    milvus.has_collection.return_value = False

    assert MemoryShares.load(milvus) == {}
