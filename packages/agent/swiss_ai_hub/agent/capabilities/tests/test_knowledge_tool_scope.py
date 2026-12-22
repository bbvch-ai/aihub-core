"""The knowledge tool offers the profile's collections, or every readable one, plus those the user referenced, and
only while they exist and the asking user may read them."""

from unittest.mock import MagicMock

from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.events.agent import KnowledgeReference
from swiss_ai_hub.core.persistence import MilvusVectorStoreConfig

from swiss_ai_hub.agent.capabilities.knowledge.knowledge_tool_config import KnowledgeToolConfig
from swiss_ai_hub.agent.capabilities.knowledge.knowledge_tool_scope import KnowledgeToolScope
from swiss_ai_hub.agent.capabilities.knowledge.knowledge_tool_source import KnowledgeToolSource

POLICIES = KnowledgeReference(database="hr", namespace="policies")
REPORTS = KnowledgeReference(database="hr", namespace="reports")
CONTRACTS = KnowledgeReference(database="legal", namespace="contracts")
LIVE = {"hr": ["policies", "reports"], "legal": ["contracts"]}


def _namespaces_of(database: str) -> list[str]:
    return LIVE.get(database, [])


def _access(readable: set[tuple[str, str]]) -> MagicMock:
    access = MagicMock()
    access.has_access_to_knowledge_namespace.side_effect = lambda database, namespace: (database, namespace) in readable
    return access


def _listing(*stores: MilvusVectorStoreConfig, everything: bool = False) -> KnowledgeToolConfig:
    return KnowledgeToolConfig(
        every_readable_collection=everything, sources=[KnowledgeToolSource(vector_store=store) for store in stores]
    )


def _scope(
    config: KnowledgeToolConfig, references: list[KnowledgeReference], access: MagicMock | None
) -> list[KnowledgeReference]:
    return KnowledgeToolScope.collections(
        config, references, access, namespaces_of=_namespaces_of, databases=lambda: list(LIVE)
    )


def test_a_listed_database_offers_the_named_collections_the_user_may_read():
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", index_namespaces=["policies", "reports"]))

    assert _scope(config, [], _access({("hr", "policies")})) == [POLICIES]


def test_a_whole_listed_database_offers_its_live_collections():
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", all_namespaces=True))

    assert _scope(config, [], None) == [POLICIES, REPORTS]


def test_a_listed_collection_that_no_longer_exists_is_not_offered():
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", index_namespaces=["policies", "archive"]))

    assert _scope(config, [], None) == [POLICIES]


def test_every_readable_collection_spans_all_databases():
    access = _access({("hr", "reports"), ("legal", "contracts")})

    assert _scope(_listing(everything=True), [], access) == [REPORTS, CONTRACTS]


def test_every_readable_collection_needs_a_user_to_read_for():
    config = _listing(MilvusVectorStoreConfig(collection_name="legal", all_namespaces=True), everything=True)

    assert _scope(config, [], None) == [CONTRACTS]


def test_referenced_collections_are_offered_on_top_once():
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", index_namespaces=["policies"]))

    assert _scope(config, [POLICIES, CONTRACTS], None) == [POLICIES, CONTRACTS]


def test_a_referenced_collection_the_user_may_not_read_is_not_offered():
    assert _scope(_listing(), [REPORTS], _access({("hr", "policies")})) == []


def _narrowed(config: KnowledgeToolConfig, references: list[KnowledgeReference], access: MagicMock | None):
    return KnowledgeToolScope.narrowed_collections(
        config, references, access, namespaces_of=_namespaces_of, databases=lambda: list(LIVE)
    )


def test_without_references_the_narrowed_scope_is_the_profiles():
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", all_namespaces=True))

    scope = _narrowed(config, [], _access({("hr", "policies")}))

    assert scope.collections == [POLICIES]
    assert scope.ignored == []


def test_references_pick_among_the_profiles_collections():
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", all_namespaces=True))

    assert _narrowed(config, [REPORTS], None).collections == [REPORTS]


def test_a_reference_outside_the_profile_never_widens_the_scope():
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", index_namespaces=["policies"]))

    scope = _narrowed(config, [POLICIES, CONTRACTS], None)

    assert scope.collections == [POLICIES]
    assert scope.ignored == [CONTRACTS]


def test_references_that_pick_nothing_leave_the_profiles_scope():
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", all_namespaces=True))

    scope = _narrowed(config, [CONTRACTS], None)

    assert scope.collections == [POLICIES, REPORTS]
    assert scope.ignored == [CONTRACTS]


def test_a_referenced_collection_the_user_may_not_read_is_ignored():
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", all_namespaces=True))

    scope = _narrowed(config, [REPORTS], _access({("hr", "policies")}))

    assert scope.collections == [POLICIES]
    assert scope.ignored == [REPORTS]


def test_a_token_scope_narrows_what_the_owner_may_read():
    """The tool already narrows by the injected checker, which holds the scope of the API token behind the run, so a
    scoped run is offered only the collections its scope names (#2653)."""
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", all_namespaces=True), everything=True)
    access = AccessChecker(
        ["aihub.user.>"],
        tenant_access_rules=["aihub.user.>"],
        scope_access_rules=["aihub.user.service.agent", "aihub.user.knowledge.hr.policies"],
    )

    assert _scope(config, [CONTRACTS], access) == [POLICIES]


def _refused(config: KnowledgeToolConfig, access: MagicMock | None) -> list[KnowledgeReference]:
    return KnowledgeToolScope.refused(config, access, namespaces_of=_namespaces_of)


def test_the_listed_collections_the_user_may_not_read_are_named():
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", index_namespaces=["policies", "reports"]))

    assert _refused(config, _access({("hr", "policies")})) == [REPORTS]


def test_a_listed_whole_database_names_its_unreadable_live_collections():
    config = _listing(
        MilvusVectorStoreConfig(collection_name="hr", all_namespaces=True),
        MilvusVectorStoreConfig(collection_name="hr", index_namespaces=["reports"]),
    )

    assert _refused(config, _access({("hr", "policies")})) == [REPORTS]


def test_every_readable_collection_refuses_nothing():
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", index_namespaces=["policies"]), everything=True)

    assert _refused(config, _access(set())) == []


def test_a_run_without_a_user_is_refused_nothing():
    config = _listing(MilvusVectorStoreConfig(collection_name="hr", index_namespaces=["policies"]))

    assert _refused(config, None) == []
