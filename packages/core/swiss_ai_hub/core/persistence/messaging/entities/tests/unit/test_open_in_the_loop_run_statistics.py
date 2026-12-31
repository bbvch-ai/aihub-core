"""A run's in-the-loop requests are open until a response, failure or timeout names them, matched by id."""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from mongoengine import connect, disconnect

from swiss_ai_hub.core.infrastructure.api.ai_hub_settings import AIHubSettings
from swiss_ai_hub.core.infrastructure.mongo.mongo_settings import MongoSettings
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.topic_managers.agents.agent_topic_manager import AgentTopicManager

THREAD_ID = f"test-open-in-the-loop-{uuid.uuid4()}"
CONTROL, DISPLAY = AgentTopicManager.CONTROL_EVENT, AgentTopicManager.DISPLAY_EVENT
BOTH_PLANES = (CONTROL, DISPLAY)
START_TIME = 1_730_000_000_000_000_000
AITL_REQUEST = ["AgentInTheLoopRequestEvent", "ControlEvent", "DisplayEvent"]
AITL_RESPONSE = ["AgentInTheLoopResponseEvent", "ControlAndDisplayEvent"]
AITL_EXCEPTION = ["AgentInTheLoopExceptionEvent", "ControlAndDisplayEvent"]
AITL_TIMEOUT = ["AgentInTheLoopTimeoutEvent", "InTheLoopTimeoutEvent"]
HITL_REQUEST = ["HumanInTheLoopRequestEvent", "ControlEvent", "DisplayEvent"]
HITL_RESPONSE = ["HumanInTheLoopResponseEvent", "ControlAndDisplayEvent"]
BITL_REQUEST = ["BotInTheLoopRequestEvent", "ControlEvent", "DisplayEvent"]
BITL_TIMEOUT = ["BotInTheLoopTimeoutEvent", "InTheLoopTimeoutEvent"]


@pytest.fixture(autouse=True)
def mongo_connection() -> Iterator[None]:
    connect(db=AIHubSettings().MONGO_MAIN_DB_NAME, host=MongoSettings().CONNECTION_STRING.get_secret_value())
    yield
    PersistedAgentEventEntity.objects(thread_id=THREAD_ID).delete()
    disconnect()


@pytest.fixture
def run_id() -> str:
    return f"run-{uuid.uuid4()}"


def _persist(run_id: str, parents: list[str], event_id: str, offset: int, planes: tuple[str, ...], **data: Any) -> None:
    for plane in planes:
        PersistedAgentEventEntity(
            agent_class="TestAgent",
            agent_id="test",
            thread_id=THREAD_ID,
            display_id="display",
            run_id=run_id,
            event_id=event_id,
            event_type=plane,
            event_name=parents[0],
            event_data={"event_id": event_id, "created_at": START_TIME + offset, **data},
            event_parents=parents,
        ).save()


def _run_statistics(run_id: str) -> dict[str, Any]:
    [run] = [
        run for run in PersistedAgentEventEntity.get_aggregated_run_statistics(THREAD_ID) if run["run_id"] == run_id
    ]
    return run


def test_a_late_answer_to_a_timed_out_request_does_not_hide_a_request_still_open(run_id: str):
    _persist(run_id, AITL_REQUEST, "request-a", 0, BOTH_PLANES)
    _persist(run_id, AITL_REQUEST, "request-b", 1, BOTH_PLANES)
    _persist(run_id, AITL_TIMEOUT, "timeout-a", 2, (DISPLAY,), request_event_id="request-a")
    _persist(run_id, AITL_RESPONSE, "late-response-a", 3, BOTH_PLANES, request_event_id="request-a")

    run = _run_statistics(run_id)

    assert run["open_aitl"] is True
    assert run["aitl_request_events"] == 2
    assert run["aitl_response_events"] == 1
    assert run["aitl_timeout_events"] == 1


def test_requests_settled_by_an_answer_a_failure_and_a_timeout_are_not_open(run_id: str):
    _persist(run_id, AITL_REQUEST, "request-a", 0, BOTH_PLANES)
    _persist(run_id, AITL_REQUEST, "request-b", 1, BOTH_PLANES)
    _persist(run_id, AITL_REQUEST, "request-c", 2, BOTH_PLANES)
    _persist(run_id, AITL_RESPONSE, "response-a", 3, BOTH_PLANES, request_event_id="request-a")
    _persist(run_id, AITL_EXCEPTION, "exception-b", 4, BOTH_PLANES, request_event_id="request-b")
    _persist(run_id, AITL_TIMEOUT, "timeout-c", 5, (DISPLAY,), request_event_id="request-c")
    _persist(run_id, AITL_RESPONSE, "late-response-c", 6, BOTH_PLANES, request_event_id="request-c")

    assert _run_statistics(run_id)["open_aitl"] is False


def test_a_human_response_settles_the_request_it_embeds(run_id: str):
    _persist(run_id, HITL_REQUEST, "question-a", 0, BOTH_PLANES)
    _persist(run_id, HITL_REQUEST, "question-b", 1, BOTH_PLANES)
    _persist(run_id, HITL_RESPONSE, "answer-a", 2, BOTH_PLANES, request_event={"event_id": "question-a"})

    run = _run_statistics(run_id)

    assert run["open_hitl"] is True
    assert run["hitl_settled_request_ids"] == ["question-a"]


def test_a_bot_question_settled_by_its_timeout_is_not_open(run_id: str):
    _persist(run_id, BITL_REQUEST, "bot-question", 0, BOTH_PLANES)
    _persist(run_id, BITL_TIMEOUT, "bot-timeout", 1, (DISPLAY,), request_event_id="bot-question")

    run = _run_statistics(run_id)

    assert run["open_bitl"] is False
    assert run["has_timeouts"] is True
