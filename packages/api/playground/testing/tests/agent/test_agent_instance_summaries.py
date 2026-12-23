"""Reads that go through every instance of the hub must not build each instance's full DTO.

That build validates the class's form several times per instance on the event loop, which froze the API for seconds
on a hub with hundreds of instances.
"""

from datetime import datetime, timedelta
from unittest.mock import PropertyMock, patch

import pytest
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.access.access_level import AccessLevel
from swiss_ai_hub.core.i18n import LocaleHandler, LocaleString
from swiss_ai_hub.core.persistence import AgentClassEntity, AgentConfigEntityDocument

from swiss_ai_hub.api.routes.access.access_resource_enumerator import AccessResourceEnumerator
from swiss_ai_hub.api.routes.agent.agent_service import AgentService
from swiss_ai_hub.api.routes.my_account.access_catalog_service import AccessCatalogService
from swiss_ai_hub.api.routes.openai.openai_service import OpenaiService

pytestmark = pytest.mark.beanie

T = LocaleHandler("en")


async def _store_class(
    agent_class: str,
    *,
    online: bool = True,
    conversational: bool = True,
    features: list[str] | None = None,
    feature_config_fields: dict[str, str] | None = None,
) -> None:
    await AgentClassEntity(
        agent_class=agent_class,
        name=LocaleString(en=agent_class),
        is_conversational=conversational,
        supported_features=features or [],
        feature_config_fields=feature_config_fields or {},
        start_events=[],
        stop_events=[],
        network_graph={},
        last_discovered=datetime.now() if online else datetime.now() - timedelta(days=30),
    ).insert()


async def _store_instance(agent_class: str, agent_id: str, config_data: dict | None = None) -> None:
    await AgentConfigEntityDocument(
        agent_class=agent_class,
        agent_id=agent_id,
        name=LocaleString(en=f"{agent_id} name"),
        description=LocaleString(en="A profile"),
        icon="meteor-icons:robot",
        config_data=config_data or {},
    ).insert()


@pytest.fixture
def form_must_not_be_read():
    with patch.object(AgentClassEntity, "form_elements", new_callable=PropertyMock) as form_elements:
        yield
    form_elements.assert_not_called()


async def test_summaries_are_grouped_by_class_and_filtered_by_online_status() -> None:
    await _store_class("Chat")
    await _store_class("Retired", online=False)
    await _store_instance("Chat", "a")
    await _store_instance("Retired", "old")
    await _store_instance("Chat", "b")
    await _store_instance("NeverRegistered", "orphan")

    async def listed(online: bool | None) -> list[tuple[str, str]]:
        summaries = await AgentService.get_agent_instance_summaries(T, online=online)
        return [(summary.agent_class, summary.name) for summary in summaries]

    assert await listed(None) == [("Chat", "a name"), ("Chat", "b name"), ("Retired", "old name")]
    assert await listed(True) == [("Chat", "a name"), ("Chat", "b name")]
    assert await listed(False) == [("Retired", "old name")]


async def test_account_lists_name_and_level_of_the_accessible_agents(form_must_not_be_read: None) -> None:
    await _store_class("Chat")
    for agent_id in ("managed", "used", "denied"):
        await _store_instance("Chat", agent_id)
    rules = ["aihub.admin.agent.Chat.managed", "aihub.user.agent.Chat.used"]
    checker = AccessChecker(user_access_rules=rules, tenant_access_rules=["aihub.admin.>", "aihub.user.>"])

    entries = await AccessCatalogService._agent_entries(checker, T, include_denied=False)

    assert [(entry.name, entry.level) for entry in entries] == [
        ("managed name", AccessLevel.ACCESS_ADMIN),
        ("used name", AccessLevel.ACCESS_USER),
    ]


async def test_model_list_offers_online_conversational_agents_the_user_may_use(form_must_not_be_read: None) -> None:
    await _store_class("Chat")
    await _store_class("Batch", conversational=False)
    await _store_class("Retired", online=False)
    for agent_class, agent_id in (("Chat", "mine"), ("Chat", "denied"), ("Batch", "mine"), ("Retired", "mine")):
        await _store_instance(agent_class, agent_id)
    rules = [f"aihub.user.agent.{agent_class}.mine" for agent_class in ("Chat", "Batch", "Retired")]
    checker = AccessChecker(user_access_rules=rules, tenant_access_rules=["aihub.user.>"])

    assert [model.id for model in await OpenaiService.agent_models(checker, T)] == ["Chat/mine"]


async def test_access_catalogue_lists_every_instance(form_must_not_be_read: None) -> None:
    await _store_class("Chat")
    await _store_instance("Chat", "a")

    with patch.object(AgentService, "get_agent_classes", return_value=[]):
        tree = await AccessResourceEnumerator.agent_tree(T)

    [node] = tree.instances_by_class["Chat"]
    assert (node.value, node.label, node.is_conversational) == ("a", "a name", True)


async def test_discovery_sync_reads_online_instances_with_the_features_their_profiles_offer(
    form_must_not_be_read: None,
) -> None:
    await _store_class(
        "Universal", features=["code_interpreter", "web_search"], feature_config_fields={"web_search": "web_search"}
    )
    await _store_class("Batch", conversational=False)
    await _store_class("Retired", online=False)
    await _store_instance("Universal", "searching", {"web_search": {"max_results": 5}})
    await _store_instance("Universal", "offline", {"web_search": None})
    await _store_instance("Batch", "nightly")
    await _store_instance("Retired", "old")

    instances = await AgentService.get_online_agent_instance_features(T)

    assert sorted(
        (inst.agent_class, inst.agent_id, inst.name, inst.is_conversational, inst.supported_features)
        for inst in instances
    ) == [
        ("Batch", "nightly", "nightly name", False, []),
        ("Universal", "offline", "offline name", True, ["code_interpreter"]),
        ("Universal", "searching", "searching name", True, ["code_interpreter", "web_search"]),
    ]
