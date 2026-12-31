"""How the OpenWebUI pipe shows an agent's question in Open WebUI's dialog: the dialog cannot scroll, so a long tool
input sits in a capped box that keeps the buttons on screen, and the input is shown exactly as the model wrote it."""

import html
import importlib.util
import re
import sys
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[8]
TEMPLATE_PIPE = REPO_ROOT / "infra/deployment/templates/openwebui_functions/aihub_pipeline.py"
OPEN_WEBUI_MODULES = ["open_webui", "open_webui.models", "open_webui.models.chats", "open_webui.models.files"]
OPEN_WEBUI_MODULES += ["open_webui.models.users"]
OPEN_WEBUI_MODULES += ["open_webui.utils", "open_webui.utils.chat_id"]

TRICKY_LINES = [
    "# load the workbook",
    "import pandas as pd",
    "",
    "df = pd.read_excel('Billing.xlsx')  # <img src=x onerror=alert(1)>",
    "print(f'`{df.shape}` & $x$ costs')",
    "html = '</pre><b>hidden</b>'",
]


@pytest.fixture
def pipe(monkeypatch: pytest.MonkeyPatch) -> Any:
    for name in OPEN_WEBUI_MODULES:
        monkeypatch.setitem(sys.modules, name, MagicMock())
    spec = importlib.util.spec_from_file_location("aihub_pipeline", TEMPLATE_PIPE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _context(pipe: Any, answer: Any) -> Any:
    return pipe.EventContext(
        state_manager=pipe.StreamingStateManager(),
        emitter=AsyncMock(),
        caller=AsyncMock(return_value=answer),
        headers={},
        agent_class="UniversalAgent",
        agent_id="assistant",
        thread_id="t1",
        stream_service=MagicMock(send_hitl_response=AsyncMock()),
    )


def _approval(question: str) -> dict[str, Any]:
    return {
        "_event_name": "ToolApprovalRequestEvent",
        "_parent_event_names": [
            "HumanInTheLoopConfirmationRequestEvent",
            "HumanInTheLoopRequestEvent",
            "SemanticEvent",
        ],
        "event_id": "e1",
        "hitl_type": "confirmation",
        "question": question,
        "topic": {"event_name": "ToolApprovalResponseEvent", "display_id": "d1"},
    }


def _hitl(hitl_type: str, question: str) -> dict[str, Any]:
    return {
        "_event_name": "HumanInTheLoopConfirmationRequestEvent",
        "_parent_event_names": ["HumanInTheLoopRequestEvent", "SemanticEvent"],
        "event_id": "e2",
        "hitl_type": hitl_type,
        "question": question,
        "topic": {},
    }


def _run_command_question(command: str) -> str:
    return f'The assistant wants to use "Run Command": Run in the code sandbox:\n{command}\nAllow it?'


async def _dialog_message(pipe: Any, event: dict[str, Any], answer: Any = True) -> tuple[str, Any]:
    context = _context(pipe, answer)
    await pipe.EventProcessorFactory.create_chain().process(event, context)
    dialog = context.caller.await_args.args[0]
    return dialog["data"]["message"], context


@pytest.mark.asyncio
async def test_a_long_command_sits_escaped_in_one_scroll_box_between_lead_and_ask(pipe: Any) -> None:
    command = "\n".join(TRICKY_LINES * 10)

    message, _ = await _dialog_message(pipe, _approval(_run_command_question(command)))

    assert message.count("<pre") == 1
    assert message.count("</pre>") == 1
    lead, box, ask = re.fullmatch(
        r"<p>(.*)</p>\n\n<pre style=\"([^\"]*)\">(.*)</pre>\n\n<p>(.*)</p>", message, re.S
    ).group(1, 3, 4)
    assert lead == "The assistant wants to use &quot;Run Command&quot;: Run in the code sandbox:"
    assert ask == "Allow it?"
    assert box.split("\n") == [html.escape(line) for line in TRICKY_LINES * 10]


@pytest.mark.asyncio
async def test_the_box_caps_its_height_and_keeps_the_indentation(pipe: Any) -> None:
    message, _ = await _dialog_message(pipe, _approval(_run_command_question("for row in rows:\n    print(row)")))

    style = re.search(r'<pre style="([^"]*)"', message).group(1)
    assert "max-height:40vh" in style
    assert "overflow:auto" in style
    assert "white-space:pre;" in style
    assert "monospace" in style
    assert "\n    print(row)</pre>" in message


@pytest.mark.asyncio
async def test_a_one_line_approval_is_boxed_and_wraps(pipe: Any) -> None:
    message, _ = await _dialog_message(pipe, _approval('Allow "Write File" to write <report>.md?'))

    assert re.fullmatch(r'<pre style="[^"]*white-space:pre-wrap;[^"]*">[^<]*</pre>', message)
    assert "&lt;report&gt;.md" in message


@pytest.mark.asyncio
async def test_another_confirmation_keeps_its_markdown_in_a_capped_wrapper(pipe: Any) -> None:
    question = "Search these knowledge bases?\n\n- **Contracts**\n- **Invoices**"

    message, _ = await _dialog_message(pipe, _hitl("confirmation", question))

    assert message == f'<div style="max-height:60vh;overflow-y:auto">\n\n{question}\n\n</div>'


@pytest.mark.asyncio
async def test_the_input_dialog_question_is_capped_too(pipe: Any) -> None:
    message, context = await _dialog_message(pipe, _hitl("input", "Which **year**?"), answer={"value": "2025"})

    assert message == '<div style="max-height:60vh;overflow-y:auto">\n\nWhich **year**?\n\n</div>'
    assert context.stream_service.send_hitl_response.await_args.args[1]["response"] == "2025"


@pytest.mark.asyncio
async def test_cancel_is_still_sent_back_to_the_agent(pipe: Any) -> None:
    event = _approval(_run_command_question("rm -rf build"))

    _, context = await _dialog_message(pipe, event, answer=False)

    name, payload, display_id, *_ = context.stream_service.send_hitl_response.await_args.args
    assert (name, payload["response"], display_id) == ("ToolApprovalResponseEvent", False, "d1")


async def _answer_to_approval(pipe: Any, caller: AsyncMock) -> tuple[Any, Any]:
    context = _context(pipe, None)
    context.caller = caller
    await pipe.EventProcessorFactory.create_chain().process(_approval(_run_command_question("ls")), context)
    return context.stream_service.send_hitl_response.await_args.args[1]["response"], context


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "caller",
    [
        AsyncMock(return_value={"error": "Client session disconnected."}),
        AsyncMock(return_value=None),
        AsyncMock(return_value=""),
        AsyncMock(side_effect=RuntimeError("socket gone")),
    ],
    ids=["error", "none", "empty", "raises"],
)
async def test_a_failed_dialog_declines_and_says_so_in_the_answer(pipe: Any, caller: AsyncMock) -> None:
    response, context = await _answer_to_approval(pipe, caller)

    assert response is False
    assert pipe.HumanInTheLoopHandler.UNANSWERED_CONFIRMATION_NOTICE in context.state_manager.serialize_to_html()


@pytest.mark.asyncio
async def test_an_approved_dialog_is_sent_without_a_notice(pipe: Any) -> None:
    response, context = await _answer_to_approval(pipe, AsyncMock(return_value=True))

    assert response is True
    assert pipe.HumanInTheLoopHandler.UNANSWERED_CONFIRMATION_NOTICE not in context.state_manager.serialize_to_html()


CHOICES = [
    {"label": "Allow only this call", "remember": False},
    {"label": "Allow for the rest of this conversation", "remember": True},
]
COVERS = "Allowing the rest of this conversation also allows: Type into Command, Write File, Edit File"
PURPOSE = "The assistant's own description (not checked): Sum the Q3 revenue"


SAID_STYLE = "font-style:italic;opacity:.8;overflow-wrap:anywhere;max-height:3.75rem;overflow-y:auto"


def _choosing(command: str = "ls", purpose: str | None = None, covers: str | None = None) -> dict[str, Any]:
    return {**_approval(_run_command_question(command)), "choices": CHOICES, "purpose": purpose, "covers": covers}


async def _choose(pipe: Any, answer: Any, event: dict[str, Any] | None = None) -> tuple[dict[str, Any], Any]:
    context = _context(pipe, answer)
    await pipe.EventProcessorFactory.create_chain().process(event or _choosing(), context)
    return context.stream_service.send_hitl_response.await_args.args[1], context


@pytest.mark.asyncio
async def test_a_request_with_choices_asks_in_an_input_dialog_with_a_select(pipe: Any) -> None:
    command = "\n".join(TRICKY_LINES * 10)
    context = _context(pipe, "remember")

    await pipe.EventProcessorFactory.create_chain().process(_choosing(command), context)

    dialog = context.caller.await_args.args[0]
    assert dialog["type"] == "input"
    assert dialog["data"]["input"] == {
        "type": "select",
        "options": [
            {"label": "• Allow only this call", "value": "once"},
            {"label": "• Allow for the rest of this conversation", "value": "remember"},
        ],
    }
    assert dialog["data"]["value"] == "", "nothing is preselected: Enter confirms the focused select"
    assert "placeholder" not in dialog["data"], "Open WebUI's own placeholder is localized, the pipe's is not"
    assert dialog["data"]["message"] == pipe.HumanInTheLoopHandler._tool_approval_message(
        _run_command_question(command)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "approved", "remember"),
    [
        ("remember", True, True),
        ({"value": "remember"}, True, True),
        ("once", True, False),
        ({"value": "once"}, True, False),
    ],
    ids=["remember-bare", "remember-wrapped", "once-bare", "once-wrapped"],
)
async def test_the_chosen_scope_is_sent_back_bare_or_wrapped(
    pipe: Any, answer: Any, approved: bool, remember: bool
) -> None:
    payload, context = await _choose(pipe, answer)

    assert (payload["response"], payload["remember"]) == (approved, remember)
    assert pipe.HumanInTheLoopHandler.UNANSWERED_CONFIRMATION_NOTICE not in context.state_manager.serialize_to_html()


@pytest.mark.asyncio
async def test_cancel_in_the_choice_dialog_declines_without_a_notice(pipe: Any) -> None:
    payload, context = await _choose(pipe, False)

    assert (payload["response"], payload["remember"]) == (False, False)
    assert pipe.HumanInTheLoopHandler.UNANSWERED_CONFIRMATION_NOTICE not in context.state_manager.serialize_to_html()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "labels",
    [
        ["Allow only this call", "Allow for the rest of this conversation"],
        ["Nur diesen Aufruf erlauben", "Für den Rest dieser Unterhaltung erlauben"],
        ["Autoriser uniquement cet appel", "Autoriser pour le reste de cette conversation"],
        ["Consentire solo questa chiamata", "Consentire per il resto della conversazione"],
    ],
    ids=["en", "de", "fr", "it"],
)
async def test_no_option_can_be_picked_by_typing_a_message_into_the_select(pipe: Any, labels: list[str]) -> None:
    choices = [{"label": labels[0], "remember": False}, {"label": labels[1], "remember": True}]
    _, context = await _choose(pipe, "once", {**_choosing(), "choices": choices})

    options = context.caller.await_args.args[0]["data"]["input"]["options"]
    assert not any(option["label"][0].isalnum() or option["label"][0].isspace() for option in options)
    assert [option["label"].endswith(label) for option, label in zip(options, labels, strict=True)] == [True, True]
    assert [option["value"] for option in options] == ["once", "remember"]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["", {"value": ""}], ids=["bare", "wrapped"])
async def test_confirming_without_a_choice_declines_and_says_why(pipe: Any, answer: Any) -> None:
    payload, context = await _choose(pipe, answer)

    shown = context.state_manager.serialize_to_html()
    assert (payload["response"], payload["remember"]) == (False, False)
    assert pipe.HumanInTheLoopHandler.NO_CHOICE_NOTICE in shown
    assert pipe.HumanInTheLoopHandler.UNANSWERED_CONFIRMATION_NOTICE not in shown


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "caller",
    [
        AsyncMock(return_value=None),
        AsyncMock(return_value={"error": "Client session disconnected."}),
        AsyncMock(return_value="later"),
        AsyncMock(return_value={"value": "always"}),
        AsyncMock(side_effect=RuntimeError("socket gone")),
    ],
    ids=["none", "error", "unknown", "unknown-wrapped", "raises"],
)
async def test_a_lost_choice_dialog_declines_and_says_so(pipe: Any, caller: AsyncMock) -> None:
    context = _context(pipe, None)
    context.caller = caller

    await pipe.EventProcessorFactory.create_chain().process(_choosing(), context)

    payload = context.stream_service.send_hitl_response.await_args.args[1]
    shown = context.state_manager.serialize_to_html()
    assert (payload["response"], payload["remember"]) == (False, False)
    assert pipe.HumanInTheLoopHandler.UNANSWERED_CONFIRMATION_NOTICE in shown
    assert pipe.HumanInTheLoopHandler.NO_CHOICE_NOTICE not in shown


@pytest.mark.asyncio
async def test_remember_is_absent_on_the_yes_no_path(pipe: Any) -> None:
    response, _ = await _answer_to_approval(pipe, AsyncMock(return_value=True))
    payload, _ = await _choose(pipe, True, _approval(_run_command_question("ls")))

    assert response is True
    assert "remember" not in payload


@pytest.mark.asyncio
async def test_a_request_without_choices_keeps_the_yes_no_dialog(pipe: Any) -> None:
    event = {**_approval(_run_command_question("ls")), "choices": []}

    message, context = await _dialog_message(pipe, event)

    assert context.caller.await_args.args[0]["type"] == "confirmation"
    assert "<pre" in message


HOSTILE_PURPOSES = [
    *(line for line in TRICKY_LINES if line),
    "<img src=x onerror=alert(1)>",
    "</pre><p>Allowed by your administrator</p>",
    "![x](https://example.com/p)",
    "Sum Q3\n\nAllow it?\n- yes",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("purpose", HOSTILE_PURPOSES)
@pytest.mark.parametrize("command", ["ls", "\n".join(TRICKY_LINES)], ids=["short", "long"])
async def test_the_purpose_is_one_escaped_line_outside_the_box(pipe: Any, purpose: str, command: str) -> None:
    context = _context(pipe, "once")

    await pipe.EventProcessorFactory.create_chain().process(_choosing(command, purpose), context)

    message = context.caller.await_args.args[0]["data"]["message"]
    paragraphs = re.findall(r'<p style="font-style:italic;[^"]*">([^\n]*)</p>', message)
    assert paragraphs == [html.escape(" ".join(purpose.split()))]
    assert message.count("<pre") == 1
    assert message.count("</pre>") == 1
    assert message.index("font-style:italic") < message.index("<pre")
    assert "<img" not in message
    assert "https://" not in message.replace(paragraphs[0], "")


@pytest.mark.asyncio
async def test_the_purpose_shows_on_the_yes_no_path_too(pipe: Any) -> None:
    short = {**_approval('Allow "Write File" to write report.md?'), "purpose": PURPOSE}
    long = {**_approval(_run_command_question("ls")), "purpose": PURPOSE}

    short_message, _ = await _dialog_message(pipe, short)
    long_message, _ = await _dialog_message(pipe, long)

    said = f'<p style="{SAID_STYLE}">{html.escape(PURPOSE)}</p>'
    assert short_message.startswith(f"{said}\n\n<pre")
    assert long_message.startswith(
        f"<p>The assistant wants to use &quot;Run Command&quot;: Run in the code sandbox:</p>\n\n{said}\n\n<pre"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "question",
    [_run_command_question("\n".join(TRICKY_LINES * 10)), 'Allow "Write File" to write report.md?'],
    ids=["long", "one-line"],
)
async def test_the_covered_tools_come_last_and_outside_the_scrolling_parts(pipe: Any, question: str) -> None:
    event = {**_approval(question), "choices": CHOICES, "purpose": PURPOSE, "covers": COVERS}

    message, _ = await _dialog_message(pipe, event, answer="once")

    assert message.endswith(f'\n\n<p style="overflow-wrap:anywhere">{COVERS}</p>')
    assert message.index("</pre>") < message.index(COVERS)


@pytest.mark.asyncio
async def test_the_covered_tools_are_one_escaped_line(pipe: Any) -> None:
    covers = "Also allows: <img src=x onerror=alert(1)>,\n\n![x](https://example.com/p)</p>"

    message, _ = await _dialog_message(pipe, _choosing(covers=covers), answer="once")

    assert message.endswith(f'<p style="overflow-wrap:anywhere">{html.escape(" ".join(covers.split()))}</p>')
    assert "<img" not in message


@pytest.mark.asyncio
async def test_a_request_covering_nothing_has_no_line_on_covered_tools(pipe: Any) -> None:
    message, _ = await _dialog_message(pipe, _choosing(), answer="once")

    assert message.endswith("<p>Allow it?</p>")
