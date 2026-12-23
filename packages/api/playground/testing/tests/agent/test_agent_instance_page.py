"""The agent list pays for one page, not for every instance of the hub (bbvch-ai/aihub-incidents#110).

The full instance DTO validated its class's form several times per instance on the event loop, so a list of hundreds
of instances took seconds and several MB, and froze every other request while it was built.
"""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

import pytest
from fastapi import FastAPI, HTTPException, Request
from httpx import ASGITransport, AsyncClient
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.i18n import LocaleHandler, LocaleString
from swiss_ai_hub.core.persistence import AgentClassEntity, AgentConfigEntityDocument, RoleEntity

from swiss_ai_hub.api.routes.agent.agent_controller import AgentController
from swiss_ai_hub.api.routes.agent.agent_service import AgentService
from swiss_ai_hub.api.routes.agent.dto.agent_instance_list_item_dto import AgentInstanceListItemDTO

pytestmark = pytest.mark.beanie

T = LocaleHandler("en")
SEES_ALL = AccessChecker(user_access_rules=["aihub.user.>"], tenant_access_rules=["aihub.user.>"])
SIGNED_IN_USER = SimpleNamespace(
    roles=["AIHubUser"],
    acting_within_tenant=SimpleNamespace(id="tenant", access_rules=["aihub.user.>"]),
    is_sys_admin=False,
    openwebui_sys_admin=False,
    token_scope=None,
)


async def _store_class(agent_class: str, *, online: bool = True) -> None:
    await AgentClassEntity(
        agent_class=agent_class,
        name=LocaleString(en=agent_class),
        is_conversational=True,
        start_events=[],
        stop_events=[],
        network_graph={},
        last_discovered=datetime.now() if online else datetime.now() - timedelta(days=30),
    ).insert()


async def _store_instance(agent_class: str, agent_id: str, name: str | None = None) -> None:
    await AgentConfigEntityDocument(
        agent_class=agent_class,
        agent_id=agent_id,
        name=LocaleString(en=name or agent_id),
        description=LocaleString(en=f"{agent_id} description"),
        icon="meteor-icons:robot",
        config_data={"secret": "never listed"},
    ).insert()


async def _page(
    page: int = 1, page_size: int = 20, access_checker: AccessChecker = SEES_ALL, **filters: object
) -> tuple[dict[str, int], list[str]]:
    counts, items = await AgentService.get_agent_instance_page(
        T, access_checker, page=page, page_size=page_size, **filters
    )
    return counts, [f"{item.agent_class}/{item.agent_id}" for item in items]


async def test_pages_follow_class_then_name_then_id() -> None:
    await _store_class("Zeta")
    await _store_class("Alpha")
    await _store_instance("Zeta", "z1", "apple")
    await _store_instance("Alpha", "a2", "banana")
    await _store_instance("Alpha", "a1", "Banana")
    await _store_instance("Alpha", "a3", "Apple")

    assert await _page(page=1, page_size=3) == ({"Alpha": 3, "Zeta": 1}, ["Alpha/a3", "Alpha/a1", "Alpha/a2"])
    assert await _page(page=2, page_size=3) == ({"Alpha": 3, "Zeta": 1}, ["Zeta/z1"])
    assert await _page(page=3, page_size=3) == ({"Alpha": 3, "Zeta": 1}, [])


async def test_filters_narrow_both_the_page_and_the_counts() -> None:
    await _store_class("Chat")
    await _store_class("Retired", online=False)
    await _store_instance("Chat", "hr", "Human resources")
    await _store_instance("Chat", "it", "Information technology")
    await _store_instance("Retired", "old", "Old resources")

    assert await _page(online=True) == ({"Chat": 2}, ["Chat/hr", "Chat/it"])
    assert await _page(online=False) == ({"Retired": 1}, ["Retired/old"])
    assert await _page(agent_class="Retired") == ({"Retired": 1}, ["Retired/old"])
    assert await _page(search="resources") == ({"Chat": 1, "Retired": 1}, ["Chat/hr", "Retired/old"])


async def test_instances_without_access_are_neither_listed_nor_counted() -> None:
    await _store_class("Chat")
    for agent_id in ("mine", "theirs"):
        await _store_instance("Chat", agent_id)
    only_mine = AccessChecker(user_access_rules=["aihub.user.agent.Chat.mine"], tenant_access_rules=["aihub.user.>"])

    assert await _page(access_checker=only_mine) == ({"Chat": 1}, ["Chat/mine"])


async def test_only_the_requested_page_is_built_and_no_class_form_is_read() -> None:
    await _store_class("Chat")
    for index in range(30):
        await _store_instance("Chat", f"agent-{index:02d}")

    with (
        patch.object(
            AgentInstanceListItemDTO,
            "from_class_and_summary",
            autospec=True,
            side_effect=AgentInstanceListItemDTO.from_class_and_summary,
        ) as build,
        patch.object(AgentClassEntity, "form_elements", new_callable=PropertyMock) as form_elements,
    ):
        counts, items = await _page(page=2, page_size=5)

    assert counts == {"Chat": 30}
    assert items == [f"Chat/agent-{index:02d}" for index in range(5, 10)]
    assert build.call_count == 5
    form_elements.assert_not_called()


async def test_a_record_that_fails_to_build_is_skipped_and_still_counted() -> None:
    await _store_class("Chat")
    for agent_id in ("a", "b", "c"):
        await _store_instance("Chat", agent_id)
    build = AgentInstanceListItemDTO.from_class_and_summary

    def fail_for_b(class_entity, summary, t, *, is_online):
        if summary.agent_id == "b":
            raise ValueError("corrupt record")
        return build(class_entity, summary, t, is_online=is_online)

    with patch.object(AgentInstanceListItemDTO, "from_class_and_summary", side_effect=fail_for_b):
        assert await _page() == ({"Chat": 3}, ["Chat/a", "Chat/c"])


@pytest.fixture
def list_client() -> AsyncClient:
    """The route with a signed-in user whose roles come from the role mock; the guard itself is not under test."""
    controller = AgentController(auth=None)
    controller.user_with_permission = lambda _template: lambda: SIGNED_IN_USER
    controller.get_all_agent_instances()
    app = FastAPI()

    @app.middleware("http")
    async def locale(request: Request, call_next):
        request.state.locale = "en"
        return await call_next(request)

    controller.mount(app, runner=None)
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    client.instances_path = "/active/agents/instances"
    return client


async def test_the_list_endpoint_answers_one_slim_page_and_checks_roles_once(list_client: AsyncClient) -> None:
    await _store_class("Chat")
    for index in range(3):
        await _store_instance("Chat", f"agent-{index}")

    with patch.object(RoleEntity, "get_access_rules_for_roles", return_value={"aihub.user.>"}) as role_query:
        async with list_client:
            response = await list_client.get(list_client.instances_path, params={"page_size": 2})

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["total"], body["page"], body["page_size"], body["total_pages"]) == (3, 1, 2, 2)
    assert body["instance_counts"] == {"Chat": 3}
    assert [item["agent_id"] for item in body["instances"]] == ["agent-0", "agent-1"]
    assert set(body["instances"][0]) == {
        "agent_class",
        "agent_id",
        "agent_config",
        "is_conversational",
        "is_schedulable",
        "supports_response_schema",
        "is_online",
    }
    assert body["instances"][0]["agent_config"] == {
        "agent_id": "agent-0",
        "name": "agent-0",
        "description": "agent-0 description",
        "icon": "meteor-icons:robot",
        "form": None,
    }
    assert role_query.call_count == 1


async def test_the_list_endpoint_refuses_a_page_size_over_100(list_client: AsyncClient) -> None:
    async with list_client:
        response = await list_client.get(list_client.instances_path, params={"page_size": 101})

    assert response.status_code == 422


async def _class_instances(agent_class: str, access_checker: AccessChecker = SEES_ALL) -> list[str]:
    items = await AgentService.get_agent_class_instances(agent_class, T, access_checker)
    return [f"{item.agent_class}/{item.agent_id}" for item in items]


async def test_class_list_holds_only_that_class_ordered_by_name_then_id() -> None:
    await _store_class("Alpha")
    await _store_class("Zeta")
    await _store_instance("Alpha", "a2", "banana")
    await _store_instance("Alpha", "a1", "Banana")
    await _store_instance("Alpha", "a3", "Apple")
    await _store_instance("Zeta", "z1", "apple")

    assert await _class_instances("Alpha") == ["Alpha/a3", "Alpha/a1", "Alpha/a2"]


async def test_class_list_leaves_out_instances_without_access_and_builds_no_form() -> None:
    await _store_class("Chat")
    for agent_id in ("mine", "theirs"):
        await _store_instance("Chat", agent_id)
    only_mine = AccessChecker(user_access_rules=["aihub.user.agent.Chat.mine"], tenant_access_rules=["aihub.user.>"])

    with patch.object(AgentClassEntity, "form_elements", new_callable=PropertyMock) as form_elements:
        assert await _class_instances("Chat", only_mine) == ["Chat/mine"]

    form_elements.assert_not_called()


async def test_class_list_of_an_unknown_class_is_a_404() -> None:
    with pytest.raises(HTTPException) as refused:
        await _class_instances("Missing")

    assert refused.value.status_code == 404


@pytest.fixture
def class_list_client() -> AsyncClient:
    controller = AgentController(auth=None)
    controller.user_with_permission = lambda _template: lambda: SIGNED_IN_USER
    controller.get_agent_class_instances()
    app = FastAPI()

    @app.middleware("http")
    async def locale(request: Request, call_next):
        request.state.locale = "en"
        return await call_next(request)

    controller.mount(app, runner=None)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_class_list_endpoint_answers_slim_items_and_checks_roles_once(class_list_client: AsyncClient) -> None:
    await _store_class("Chat")
    for index in range(3):
        await _store_instance("Chat", f"agent-{index}")

    with patch.object(RoleEntity, "get_access_rules_for_roles", return_value={"aihub.user.>"}) as role_query:
        async with class_list_client:
            response = await class_list_client.get("/active/agents/classes/Chat/instances")

    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["agent_id"] for item in body] == ["agent-0", "agent-1", "agent-2"]
    assert "configuration" not in body[0]
    assert body[0]["agent_config"]["form"] is None
    assert role_query.call_count == 1
