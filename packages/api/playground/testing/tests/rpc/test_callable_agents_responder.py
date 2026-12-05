"""An agent asking which profiles it may offer as tools gets every online profile, and no offline one, with each class's
start events once and no larger than an asking agent needs."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from swiss_ai_hub.core.events import EventSpecs
from swiss_ai_hub.core.events.agent import RAGStartEvent, UserMessageEvent
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.rpc import ListCallableAgentsResponse

from swiss_ai_hub.api.rpc.callable_agents_responder import CallableAgentsResponder

MODULE = "swiss_ai_hub.api.rpc.callable_agents_responder"
NOW = datetime(2026, 11, 27, 12, 0)


def _class(agent_class: str, online: bool, conversational: bool = True, start_events: list | None = None):
    return SimpleNamespace(
        agent_class=agent_class,
        is_conversational=conversational,
        start_events=[SimpleNamespace(to_specs=lambda spec=spec: spec) for spec in start_events or []],
        is_online_since=lambda threshold: online,
    )


def _profile(agent_id: str) -> SimpleNamespace:
    return SimpleNamespace(agent_id=agent_id, name=LocaleString(en=agent_id), description=LocaleString(en="d"))


@pytest.mark.asyncio
async def test_every_online_profile_is_listed_and_offline_ones_are_not():
    classes = [_class("RAGAgent", online=True), _class("FewShotAgent", online=False)]
    profiles = {"RAGAgent": [_profile("law"), _profile("hr")], "FewShotAgent": [_profile("faq")]}

    response = await _answer(classes, profiles)
    agents = response.with_start_events()

    assert [(agent.agent_class, agent.agent_id) for agent in agents] == [("RAGAgent", "law"), ("RAGAgent", "hr")]
    assert all(agent.is_conversational for agent in agents)


async def _answer(classes: list, profiles: dict) -> ListCallableAgentsResponse:
    with (
        patch(f"{MODULE}.AgentClassEntity.online_threshold", AsyncMock(return_value=NOW - timedelta(minutes=5))),
        patch(f"{MODULE}.AgentClassEntity.get_all", AsyncMock(return_value=classes)),
        patch(
            f"{MODULE}.AgentConfigEntityDocument.find_for_classes",
            AsyncMock(
                side_effect=lambda agent_classes: [
                    SimpleNamespace(agent_class=agent_class, **vars(profile))
                    for agent_class in agent_classes
                    for profile in profiles[agent_class]
                ]
            ),
        ),
    ):
        return await CallableAgentsResponder.online_agents()


@pytest.mark.asyncio
async def test_a_class_s_start_events_are_sent_once_and_reach_every_profile():
    rag = _class("RAGAgent", online=True, start_events=[EventSpecs.from_event_class(UserMessageEvent)])

    response = await _answer([rag], {"RAGAgent": [_profile("law"), _profile("hr")]})

    assert [agent.start_events for agent in response.agents] == [[], []]
    assert [event.event_name for event in response.start_events["RAGAgent"]] == ["UserMessageEvent"]
    assert all(agent.start_events == response.start_events["RAGAgent"] for agent in response.with_start_events())


@pytest.mark.asyncio
async def test_a_large_catalogue_stays_well_below_the_broker_s_payload_limit():
    """Every profile repeated its class's full event schemas before; 20 classes of 25 profiles passed 1 MB."""
    specs = [EventSpecs.from_event_class(UserMessageEvent), EventSpecs.from_event_class(RAGStartEvent)]
    classes = [_class(f"Agent{number}", online=True, start_events=specs) for number in range(20)]
    profiles = {agent.agent_class: [_profile(f"profile-{number}") for number in range(25)] for agent in classes}

    response = await _answer(classes, profiles)

    assert len(response.agents) == 500
    assert len(response.model_dump_json()) < 512 * 1024
