"""How the OpenWebUI pipe shows notices and failures: a notice as a card under the answer, a failure as the message's
error banner, and neither as answer text, where people read them as what the model said."""

import html
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[8]
TEMPLATE_PIPE = REPO_ROOT / "infra/deployment/templates/openwebui_functions/aihub_pipeline.py"
OPEN_WEBUI_MODULES = ["open_webui", "open_webui.models", "open_webui.models.chats", "open_webui.models.files"]
OPEN_WEBUI_MODULES += ["open_webui.models.users", "open_webui.utils", "open_webui.utils.chat_id"]

MESSAGE = "No knowledge you may read was found for <Lorem & Ipsum>."
HINT = 'Ask an administrator for access to "Lorem".'


@pytest.fixture
def pipe(monkeypatch: pytest.MonkeyPatch) -> Any:
    for name in OPEN_WEBUI_MODULES:
        monkeypatch.setitem(sys.modules, name, MagicMock())
    spec = importlib.util.spec_from_file_location("aihub_pipeline", TEMPLATE_PIPE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Recorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def __call__(self, event: dict[str, Any]) -> None:
        self.events.append(event)

    def of_type(self, event_type: str) -> list[dict[str, Any]]:
        return [event["data"] for event in self.events if event["type"] == event_type]


def _context(pipe: Any, emitter: _Recorder) -> Any:
    return pipe.EventContext(
        state_manager=pipe.StreamingStateManager(),
        emitter=emitter,
        caller=MagicMock(),
        headers={},
        agent_class="RAGAgent",
        agent_id="assistant",
        thread_id="t1",
        stream_service=MagicMock(),
    )


def _notice(message: str = MESSAGE, items: list[str] | None = None, hint: str | None = HINT, **fields: Any) -> dict:
    return {
        "_event_name": "NoticeEvent",
        "_parent_event_names": ["NoticeEvent", "DisplayEvent"],
        "kind": "skipped_knowledge",
        "severity": "warning",
        "message": message,
        "items": items or [],
        "hint": hint,
        **fields,
    }


def _chunk(text: str) -> dict[str, Any]:
    return {"_event_name": "ChunkEvent", "_parent_event_names": ["ChunkEvent"], "content": text}


async def _process(pipe: Any, context: Any, *events: dict[str, Any]) -> None:
    chain = pipe.EventProcessorFactory.create_chain()
    for event in events:
        await chain.process(event, context)


def _api_streaming(monkeypatch: pytest.MonkeyPatch, *events: dict[str, Any]) -> None:
    body = "".join(f"data: {json.dumps(event)}\n\n" for event in events) + "data: [DONE]\n\n"
    _api_answering(monkeypatch, lambda request: httpx.Response(200, text=body))


def _api_answering(monkeypatch: pytest.MonkeyPatch, answer: Any) -> None:
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(answer), **kwargs)
    )


async def _stream(pipe: Any, emitter: _Recorder, state_manager: Any) -> bool:
    auth = pipe.AuthenticationService("s" * 64, "api-key")
    return await pipe.StreamingService("http://api", auth, 60).stream_response(
        "RAGAgent",
        "assistant",
        "UserMessageEvent",
        {"content": "What does the handbook say?"},
        auth.prepare_headers("Jane Doe", "jane.doe@example.com"),
        "65f1c0ffee00000000000001",
        "65f1c0ffee00000000000002",
        emitter,
        MagicMock(),
        state_manager,
    )


@pytest.mark.asyncio
async def test_a_notice_is_shown_as_a_card_with_its_text_escaped(pipe: Any) -> None:
    emitter = _Recorder()
    context = _context(pipe, emitter)

    await _process(pipe, context, _notice(items=["<script>Handbook</script>", "Policies & Rules"]))

    [embeds] = emitter.of_type("embeds")
    assert embeds["replace"] is True
    [card] = embeds["embeds"]
    assert html.escape(MESSAGE) in card
    assert f"<li>{html.escape('<script>Handbook</script>')}</li>" in card
    assert f"<li>{html.escape('Policies & Rules')}</li>" in card
    assert html.escape(HINT) in card
    assert "<script>Handbook" not in card
    assert "iframe:height" in card


@pytest.mark.asyncio
async def test_every_card_event_carries_all_cards_of_the_message(pipe: Any) -> None:
    emitter = _Recorder()
    context = _context(pipe, emitter)

    await _process(pipe, context, _notice("First notice."), _notice("Second notice.", severity="info"))

    cards = emitter.of_type("embeds")[-1]["embeds"]
    assert len(cards) == 2
    assert "First notice." in cards[0]
    assert 'class="card warning"' in cards[0]
    assert "Second notice." in cards[1]
    assert 'class="card info"' in cards[1]


@pytest.mark.asyncio
async def test_a_notice_never_reaches_the_answer_text(pipe: Any) -> None:
    emitter = _Recorder()
    context = _context(pipe, emitter)

    await _process(pipe, context, _chunk("The handbook says "), _notice(items=["Handbook"]), _chunk("very little."))

    contents = [data["content"] for data in emitter.of_type("replace")]
    assert contents[-1] == "The handbook says very little."
    assert not any(text in content for content in contents for text in ("No knowledge", "Handbook", "administrator"))


@pytest.mark.asyncio
async def test_a_run_answering_only_with_a_notices_words_leaves_the_answer_empty(
    pipe: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    failure = {
        "_event_name": "RAGFailureStopEvent",
        "_parent_event_names": ["RAGFailureStopEvent", "RAGStopEvent", "StopEvent", "DisplayEvent"],
        "reason": "no_accessible_knowledge",
        "answer": f"{MESSAGE} {HINT}",
    }
    _api_streaming(monkeypatch, _notice(kind="no_accessible_knowledge", severity="info"), failure)
    state_manager, emitter = pipe.StreamingStateManager(), _Recorder()

    assert await _stream(pipe, emitter, state_manager)

    assert state_manager.serialize_to_html() == ""
    assert len(emitter.of_type("embeds")[-1]["embeds"]) == 1


JIRA_NOTE = "The query read “defects” as the issue type Bug."
CUT_SHORT = "This answer was cut off at the output limit and is incomplete."


def _llm_stop(text: str, notes: list[str]) -> dict[str, Any]:
    return {
        "_event_name": "LLMStopEvent",
        "_parent_event_names": ["LLMStopEvent", "LLMEvent", "StopEvent", "DisplayEvent"],
        "output_messages": [{"role": "assistant", "content": text}],
        "notes": notes,
    }


@pytest.mark.asyncio
async def test_the_notes_a_stop_keeps_for_a_calling_agent_are_never_put_into_the_answer(
    pipe: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    notice = _notice(JIRA_NOTE, kind="query_reading", hint=None)
    _api_streaming(
        monkeypatch, _chunk("Three bugs were fixed."), notice, _llm_stop("Three bugs were fixed.", [JIRA_NOTE])
    )
    state_manager, emitter = pipe.StreamingStateManager(), _Recorder()

    assert await _stream(pipe, emitter, state_manager)

    assert state_manager.serialize_to_html() == "Three bugs were fixed."
    assert len(emitter.of_type("embeds")[-1]["embeds"]) == 1


@pytest.mark.asyncio
async def test_an_empty_answer_cut_short_shows_only_its_card(pipe: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    notice = _notice(CUT_SHORT, kind="answer_cut_short", hint="Ask for a part of it.")
    _api_streaming(monkeypatch, notice, _llm_stop("", [CUT_SHORT]))
    state_manager, emitter = pipe.StreamingStateManager(), _Recorder()

    assert await _stream(pipe, emitter, state_manager)

    assert state_manager.serialize_to_html() == ""
    [card] = emitter.of_type("embeds")[-1]["embeds"]
    assert CUT_SHORT in card


@pytest.mark.asyncio
async def test_a_notice_a_delegated_run_repeats_is_shown_once(pipe: Any) -> None:
    emitter = _Recorder()
    context = _context(pipe, emitter)

    await _process(pipe, context, _notice(items=["Handbook"]), _notice(items=["Handbook"]), _notice(items=["Policies"]))

    assert [len(event["embeds"]) for event in emitter.of_type("embeds")] == [1, 2]


@pytest.mark.asyncio
async def test_an_answer_starting_with_a_notices_words_is_still_restored(
    pipe: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = f"{MESSAGE} The handbook covers onboarding and leave."
    stop = {
        "_event_name": "RAGSuccessStopEvent",
        "_parent_event_names": ["RAGSuccessStopEvent", "RAGStopEvent", "StopEvent", "DisplayEvent"],
        "answer": answer,
    }
    _api_streaming(monkeypatch, _notice(), _chunk(MESSAGE), stop)
    state_manager, emitter = pipe.StreamingStateManager(), _Recorder()

    assert await _stream(pipe, emitter, state_manager)

    assert "The handbook covers onboarding and leave." in state_manager.serialize_to_html()


@pytest.mark.asyncio
async def test_an_agent_failure_is_shown_as_the_error_banner_not_as_answer_text(pipe: Any) -> None:
    emitter = _Recorder()
    context = _context(pipe, emitter)
    failure = {"_event_name": "ExceptionEvent", "_parent_event_names": ["ExceptionEvent"], "message": "Model gone."}

    await _process(pipe, context, _chunk("Partial answer."), failure)

    assert emitter.of_type("chat:message:error") == [{"error": {"content": "Model gone."}}]
    assert emitter.of_type("status")[-1]["error"]
    assert emitter.of_type("replace")[-1]["content"] == "Partial answer."
    assert "[!CAUTION]" not in context.state_manager.serialize_to_html()


@pytest.mark.asyncio
async def test_a_structured_refusal_lists_its_items_and_hint_in_the_error_banner(
    pipe: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    detail = {"message": "You may not use some knowledge.", "items": ["Handbook", "Policies"], "hint": "Ask Jane."}
    _api_answering(monkeypatch, lambda request: httpx.Response(403, json={"detail": detail}))
    state_manager, emitter = pipe.StreamingStateManager(), _Recorder()

    assert not await _stream(pipe, emitter, state_manager)

    expected = "You may not use some knowledge.\n- Handbook\n- Policies\n\nAsk Jane."
    assert emitter.of_type("chat:message:error") == [{"error": {"content": expected}}]
    assert emitter.of_type("status")[-1]["description"] == "You may not use some knowledge."
    assert state_manager.serialize_to_html() == ""
