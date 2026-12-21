"""An agent's notices reach an OpenAI-compatible JSON caller in `aihub_notices`, beside the answer and never in its
`content`, so a client that shows only the content still reads a clean answer."""

from unittest.mock import AsyncMock, Mock, patch

import pytest
from swiss_ai_hub.core.events.agent import ChunkEvent, NoticeEvent, NoticeKind, NoticeSeverity, StopEvent
from swiss_ai_hub.core.generative_ai import LLMCosts
from swiss_ai_hub.core.routes import JsonResources
from swiss_ai_hub.core.testing.auth_utils import fake_user

from swiss_ai_hub.api.routes.openai.openai_service import OpenaiService

_SERVICE = "swiss_ai_hub.api.routes.openai.openai_service"

UNREADABLE = NoticeEvent(
    kind=NoticeKind.UNREADABLE_FILES,
    severity=NoticeSeverity.WARNING,
    message="These attached files could not be read:",
    items=["broken.pdf"],
    hint="Attach them in another format, or paste their text into the chat.",
)


async def _json_answer(notices: list[NoticeEvent]) -> dict:
    resources = JsonResources(
        stop_signal=Mock(),
        subscriber=Mock(),
        chunk_events=[ChunkEvent(content="Here is what I found.", model_name="m")],
        costs=LLMCosts.from_zero(),
        model_name="RAGAgent/hr",
        stop_event=StopEvent(),
        notices=notices,
    )
    request = Mock(stream=False, metadata=None)
    with (
        patch(f"{_SERVICE}.OpenaiService._agent_turn", new=AsyncMock(return_value=([], []))),
        patch(f"{_SERVICE}.ChatService.start_json_chat_interaction", new=AsyncMock(return_value=resources)),
        patch(f"{_SERVICE}.ChatService.wait_for_stop_then_drain", new=AsyncMock()),
        patch(f"{_SERVICE}.OpenaiService._extract_thread_and_display_id", return_value=(None, None)),
    ):
        completion = await OpenaiService.json_assistant(
            agent_class="RAGAgent",
            agent_id="hr",
            chat_completion_request=request,
            user=fake_user(),
            nc=Mock(),
            usage_limits=Mock(check_and_raise=AsyncMock()),
            external_agent_event_distributor=Mock(),
            s3_client=Mock(),
            locale="en",
        )
    return completion.model_dump(mode="json")


@pytest.mark.asyncio
async def test_notices_are_listed_beside_the_answer():
    body = await _json_answer([UNREADABLE])

    assert body["choices"][0]["message"]["content"] == "Here is what I found."
    assert body["aihub_notices"] == [
        {
            "kind": "unreadable_files",
            "severity": "warning",
            "message": "These attached files could not be read:",
            "items": ["broken.pdf"],
            "hint": "Attach them in another format, or paste their text into the chat.",
        }
    ]


@pytest.mark.asyncio
async def test_an_answer_without_notices_carries_no_extension_field():
    body = await _json_answer([])

    assert "aihub_notices" not in body
