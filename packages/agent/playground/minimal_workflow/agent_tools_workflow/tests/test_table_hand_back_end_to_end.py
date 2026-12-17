"""
A table an agent asked as a tool extracted, handed back to the asking run, through the real dispatcher (NATS + Valkey)
and the real object storage (SeaweedFS), with only the asking model scripted.

What the step-level tests cannot show: the stop event carrying the table crosses the broker, the owner check reads the
metadata the store really kept, the asking run keeps the table in its thread across turns, and the aggregation reads the
stored file. Marked self_hosted: needs the dev stack's NATS, Valkey and SeaweedFS.
"""

import json
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import Any, ClassVar

import pytest
from botocore.exceptions import ClientError
from bson import ObjectId
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from pydantic import BaseModel
from swiss_ai_hub.core.agents import AgentConfig, AgentRef
from swiss_ai_hub.core.auth import TenantIdentity, UserIdentity
from swiss_ai_hub.core.events import EventSpecs
from swiss_ai_hub.core.events.agent import (
    HandedBackTable,
    LLMEvent,
    LLMStopEvent,
    Message,
    RecordsExtractedEvent,
    ToolLoopIterationEvent,
    ToolResultEvent,
    UserMessageEvent,
)
from swiss_ai_hub.core.generative_ai import ExtractionFileStore, LiteLLMModelInfo, LLMConfig
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_table_file import ExtractedTableFile
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_table_markup import ExtractedTableMarkup
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.persistence import RoleEntity
from swiss_ai_hub.core.responder import NCResponder
from swiss_ai_hub.core.rpc import (
    CallableAgent,
    CallableStartEvent,
    ListCallableAgentsRequest,
    ListCallableAgentsResponse,
)
from swiss_ai_hub.core.testing.auth_utils import fake_user
from swiss_ai_hub.core.topic_managers import AgentTopicManager

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities import (
    AgentToolChoice,
    AgentToolFields,
    AgentTools,
    AgentToolsConfig,
    ConversationFields,
    ToolApprovalPolicy,
    ToolLoop,
    ToolLoopFields,
)
from swiss_ai_hub.agent.capabilities.agent_tools.offered_agents import OfferedAgents
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools import (
    AGGREGATE_EXTRACTED_TABLE_TOOL,
    ExtractedTableTools,
)
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig
from swiss_ai_hub.agent.runners.agent_test_runner import AgentTestRunner
from swiss_ai_hub.agent.workflow.decorators.step import step

pytestmark = pytest.mark.self_hosted

MODEL = "text-generation/test"
HANDER = AgentRef(agent_class="TableHandingAgent", agent_id="table_hander")
HANDER_TOOL = OfferedAgents._tool_name("ask_agent", CallableAgent.model_construct(**HANDER.model_dump()))
ROLE = "table-users"
PREVIEW_ROWS = 100
COLUMNS = ["Vendor", "Amount", "File"]


class HandPlan(BaseModel):
    """What the handing agent is asked to do, sent as the message so each test picks its own case."""

    rows: int = 6
    owner: str = "self"
    deleted: bool = False
    sample: bool = False
    stores: bool = True
    note_width: int = 0

    def rows_of(self) -> list[list[Any]]:
        note = "x" * self.note_width
        return [
            ["ACME AG" if index % 2 == 0 else "Hooli", index + 1, f"invoice-{index}.pdf{note}"]
            for index in range(self.rows)
        ]

    async def table(self, user: UserIdentity) -> HandedBackTable | None:
        if not self.stores:
            return None
        rows = self.rows_of()
        owner = user if self.owner == "self" else user.model_copy(update={"id": str(ObjectId())})
        extraction_id = str(ObjectId())
        file = await ExtractionFileStore.put_table(extraction_id, "invoices.csv", COLUMNS, rows, owner=owner)
        if self.deleted:
            _delete(file)
        preview = rows[:PREVIEW_ROWS]
        lines = ["| " + " | ".join(COLUMNS) + " |", "| --- | --- | --- |"]
        lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in preview]
        extracted = RecordsExtractedEvent(
            extraction_id=extraction_id,
            columns=COLUMNS,
            table=ExtractedTableMarkup.wrap("\n".join(lines), len(preview)),
            file=file,
            summary=f"{len(rows)} rows from {len(rows)} invoices.",
            sums=f"Amount: {sum(row[1] for row in rows)}",
            file_count=len(rows),
            row_count=len(preview),
            total_row_count=len(rows),
            sample=self.sample,
        )
        return HandedBackTable.of(extracted)


def _delete(file: ExtractedTableFile) -> None:
    ExtractionFileStore._client().delete_object(Bucket=file.bucket, Key=file.key)


class TableHandingAgent(Agent):
    """Stands in for the Knowledge Extraction Agent: stores a table for the asking user and hands it back."""

    name: ClassVar[LocaleString] = LocaleString(en="Table Handing Agent")
    description: ClassVar[LocaleString] = LocaleString(en="Extracts invoices into a table.")
    icon: ClassVar[str] = "mage:robot"

    @step()
    async def hand_step(self, event: UserMessageEvent) -> LLMStopEvent:
        plan = HandPlan.model_validate_json(event.messages[-1].content)
        answer = f"I extracted {plan.rows} invoice rows."
        return LLMStopEvent(
            input_messages=[],
            output_messages=[Message.from_string(role="assistant", content=answer)],
            handed_back_table=await plan.table(event.user),
        )


class TableAskingConfig(AgentToolFields, ToolLoopFields, ConversationFields, AgentConfig):
    """The asking profile: the agents it may ask and the loop's tool toggles."""


class TableAskingAssistant(Agent):
    """Stands in for the Universal Agent: asks agents as tools and aggregates the tables they hand back."""

    name: ClassVar[LocaleString] = LocaleString(en="Table Asking Assistant")
    description: ClassVar[LocaleString] = LocaleString(en="Asks agents for tables and computes over them.")
    icon: ClassVar[str] = "mage:robot"
    tools = ToolLoop.over(AgentTools, ExtractedTableTools)

    @step()
    async def loop_step(self, event: UserMessageEvent) -> ToolLoop.RunRequest:
        return TableAskingAssistant.tools.run(event.messages)

    @step()
    async def answer_step(self, finished: ToolLoop.Finished) -> LLMStopEvent:
        return LLMStopEvent(
            input_messages=finished.answer.input_messages,
            output_messages=finished.answer.output_messages,
            chat_model_name=finished.answer.chat_model_name,
        )


Call = tuple[str, dict[str, Any]]
Turn = list[Call] | str | Callable[[list[str]], list[Call] | str]


class ScriptedModel:
    """Stands in for the asking model. Which turn it plays is read from the messages, the assistant turns since the
    last user message, so an earlier run's late event never shifts the script."""

    def __init__(self) -> None:
        self.script: list[Turn] = []
        self.seen: list[tuple[list[str], list[str]]] = []

    async def turn(self, messages: list[ChatMessage], tools: list[dict] | None, *_: Any, **__: Any) -> LLMEvent:
        names = [tool["function"]["name"] for tool in tools or []]
        last_user = max((index for index, message in enumerate(messages) if message.role == MessageRole.USER))
        index = sum(1 for message in messages[last_user:] if message.role == MessageRole.ASSISTANT)
        told = [str(message.content) for message in messages[last_user:] if message.role == MessageRole.TOOL]
        self.seen.append((names, told))
        planned: Turn = self.script[index] if index < len(self.script) else f"Answer from: {told[-1:]}"
        if callable(planned):
            planned = planned(told)
        if isinstance(planned, str):
            reply = Message.from_string(role="assistant", content=planned)
        else:
            calls = [
                {
                    "id": f"call-{index}-{number}",
                    "type": "function",
                    "function": {"name": n, "arguments": json.dumps(a)},
                }
                for number, (n, a) in enumerate(planned)
            ]
            reply = Message(role="assistant", contents=[], tool_calls=calls)
        return LLMEvent(input_messages=[], output_messages=[reply], chat_model_name=MODEL)


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> ScriptedModel:
    scripted = ScriptedModel()
    monkeypatch.setattr(ToolLoop, "_turn", staticmethod(scripted.turn))
    monkeypatch.setattr(
        LiteLLMModelInfo,
        "all_models",
        staticmethod(lambda: {"data": [{"model_name": MODEL, "model_info": {"max_input_tokens": 32000}}]}),
    )
    return scripted


@pytest.fixture(autouse=True)
def roles(monkeypatch: pytest.MonkeyPatch) -> None:
    rule = f"aihub.user.agent.{HANDER.agent_class}.{HANDER.agent_id}"
    monkeypatch.setattr(
        RoleEntity,
        "get_access_rules_for_roles",
        classmethod(lambda _cls, role_names, tenant_id: {rule} if ROLE in role_names else set()),
    )


def _user(tenant: bool = True) -> UserIdentity:
    within = (
        TenantIdentity(id="__table_hand_back__", name="Hand Back", access_rules=["aihub.user.>"]) if tenant else None
    )
    return fake_user().model_copy(update={"roles": [ROLE], "acting_within_tenant": within})


def _assistant(tool_loop: ToolLoopConfig | None = None) -> AgentTestRunner:
    choice = AgentToolChoice(agent=HANDER, approval=ToolApprovalPolicy.NEVER)
    config = TableAskingConfig(
        agent_id="table_asker",
        agent_class=TableAskingAssistant.__name__,
        name=LocaleString(en="Asker"),
        description=LocaleString(en="Asks for tables"),
        llm=LLMConfig(model_name=MODEL),
        agent_tools=AgentToolsConfig(agents=[choice]),
        **({"tool_loop": tool_loop} if tool_loop else {}),
    )
    return AgentTestRunner(agent_type=TableAskingAssistant, agent_config=config)


def _hander() -> AgentTestRunner:
    config = AgentConfig(
        agent_id=HANDER.agent_id,
        agent_class=HANDER.agent_class,
        name=LocaleString(en="Hander"),
        description=LocaleString(en="Extracts invoices"),
    )
    return AgentTestRunner(agent_type=TableHandingAgent, agent_config=config)


@asynccontextmanager
async def _online(assistant: AgentTestRunner) -> AsyncGenerator[None]:
    async def listed(_request: ListCallableAgentsRequest, _subject: str) -> ListCallableAgentsResponse:
        return ListCallableAgentsResponse(
            agents=[
                CallableAgent(
                    agent_class=HANDER.agent_class,
                    agent_id=HANDER.agent_id,
                    name=LocaleString(en="Invoice extractor"),
                    description=LocaleString(en="Extracts invoices into a table"),
                    is_conversational=True,
                )
            ],
            start_events={
                HANDER.agent_class: [
                    CallableStartEvent.from_specs(EventSpecs.from_event_class(event))
                    for event in TableHandingAgent.get_start_events()
                ]
            },
        )

    responder = NCResponder(
        name="CallableAgentsStub",
        nc=assistant.nc,
        subject=AgentTopicManager().get_callable_agents_rpc_subject(),
        request_cls=ListCallableAgentsRequest,
        handler=listed,
    )
    await responder.start()
    try:
        yield
    finally:
        await responder.stop()


async def _ask(assistant: AgentTestRunner, text: str, thread_id: str, user: UserIdentity | None = None) -> None:
    hander = _hander()
    message = UserMessageEvent(
        user=user or _user(), messages=[ChatMessage(role=MessageRole.USER, content=text)], locale="en"
    )
    async with hander.test_run(), assistant.test_run(thread_id=thread_id) as topic, _online(assistant):
        await assistant.send_event_from_topic(start_event=message, topic=topic)
        await assistant.wait_for_event(LLMStopEvent, timeout=60)


def _ask_hander(plan: HandPlan) -> list[Call]:
    return [(HANDER_TOOL, {"message": plan.model_dump_json()})]


def _aggregate(**arguments: Any) -> list[Call]:
    return [(AGGREGATE_EXTRACTED_TABLE_TOOL, arguments)]


def _control(runner: AgentTestRunner, event_class: type) -> list:
    return [
        observed.event
        for observed in runner.observed_events
        if isinstance(observed.event, event_class) and observed.topic.event_type == AgentTopicManager.CONTROL_EVENT
    ]


def _results(assistant: AgentTestRunner) -> list[ToolResultEvent]:
    return _control(assistant, ToolResultEvent)


def _shown_tables(assistant: AgentTestRunner) -> list[RecordsExtractedEvent]:
    return [
        observed.event for observed in assistant.observed_events if isinstance(observed.event, RecordsExtractedEvent)
    ]


def _offered(assistant: AgentTestRunner) -> list[str]:
    return [tool.name for tool in assistant.get_event_of_class(ToolLoopIterationEvent).state.tools]


def _id_in(told: list[str], position: int = -1) -> str:
    marker = "call aggregate_extracted_table with table "
    content = [text for text in told if marker in text][position]
    return content.split(marker)[1].split(";")[0]


def _sums(rows: int) -> tuple[int, int]:
    acme = sum(index + 1 for index in range(rows) if index % 2 == 0)
    hooli = sum(index + 1 for index in range(rows) if index % 2 == 1)
    return acme, hooli


SUM_BY_VENDOR = {"measures": [{"function": "sum", "column": "Amount"}], "group_by": ["Vendor"]}


@pytest.mark.asyncio
async def test_a_handed_back_table_is_shown_and_aggregated_over_every_row_in_the_same_turn(model: ScriptedModel):
    plan = HandPlan(rows=250)
    model.script = [_ask_hander(plan), _aggregate(**SUM_BY_VENDOR)]
    assistant = _assistant()

    await _ask(assistant, "Total per vendor of all invoices?", str(ObjectId()))

    handed, aggregated = _results(assistant)[:2]
    shown = _shown_tables(assistant)
    acme, hooli = _sums(250)
    assert not handed.is_error
    assert "invoice-0.pdf" in handed.content
    assert "invoice-199.pdf" not in handed.content
    assert "call aggregate_extracted_table with table" in handed.content
    assert [table.tool_call_id for table in shown] == [handed.tool_call_id]
    assert shown[0].total_row_count == 250
    assert not aggregated.is_error
    assert str(acme) in aggregated.content
    assert str(hooli) in aggregated.content


@pytest.mark.asyncio
async def test_a_follow_up_question_aggregates_the_table_handed_back_in_an_earlier_turn(model: ScriptedModel):
    thread_id = str(ObjectId())
    model.script = [_ask_hander(HandPlan(rows=40)), "Here are your invoices."]
    first = _assistant()
    await _ask(first, "Extract all invoices.", thread_id)
    model.script = [
        _aggregate(
            measures=[{"function": "count"}], where=[{"column": "Vendor", "operator": "equals", "value": "hooli"}]
        )
    ]
    second = _assistant()

    await _ask(second, "How many are from Hooli?", thread_id)

    counted = _results(second)[0]
    assert not counted.is_error
    assert "20" in counted.content


@pytest.mark.asyncio
async def test_two_handed_back_tables_are_told_apart_by_their_ids(model: ScriptedModel):
    small, large = HandPlan(rows=4), HandPlan(rows=30)
    model.script = [
        [*_ask_hander(small), *_ask_hander(large)],
        lambda told: [
            (AGGREGATE_EXTRACTED_TABLE_TOOL, {"measures": [{"function": "count"}], "table": _id_in(told, 0)}),
            (AGGREGATE_EXTRACTED_TABLE_TOOL, {"measures": [{"function": "count"}], "table": _id_in(told, 1)}),
        ],
    ]
    assistant = _assistant()

    await _ask(assistant, "Count the rows of both tables.", str(ObjectId()))

    handed = [result for result in _results(assistant) if result.name == HANDER_TOOL]
    counts = [result.content for result in _results(assistant) if result.name == AGGREGATE_EXTRACTED_TABLE_TOOL]
    expected = sorted(["4", "30"])
    found = sorted(next(n for n in ("4", "30") if f"count: {n}" in c.lower() or f" {n}" in c) for c in counts)
    assert len(handed) == 2
    assert not any(result.is_error for result in _results(assistant))
    assert found == expected
    assert len(_shown_tables(assistant)) == 2


@pytest.mark.asyncio
async def test_a_table_over_the_preview_budget_reaches_the_model_cut_and_is_still_counted_whole(model: ScriptedModel):
    plan = HandPlan(rows=3000, note_width=400)
    model.script = [_ask_hander(plan), _aggregate(measures=[{"function": "count"}])]
    assistant = _assistant()

    await _ask(assistant, "How many invoices?", str(ObjectId()))

    handed, counted = _results(assistant)[:2]
    shown = _shown_tables(assistant)[0]
    assert not handed.is_error
    assert 0 < shown.row_count < PREVIEW_ROWS
    assert shown.total_row_count == 3000
    assert "3000" in counted.content


@pytest.mark.asyncio
async def test_a_table_stored_for_someone_else_leaves_only_the_answer_text(model: ScriptedModel):
    model.script = [_ask_hander(HandPlan(owner="other")), _aggregate(measures=[{"function": "count"}])]
    assistant = _assistant()

    await _ask(assistant, "How many invoices?", str(ObjectId()))

    handed, counted = _results(assistant)[:2]
    assert not handed.is_error
    assert handed.content == "I extracted 6 invoice rows."
    assert _shown_tables(assistant) == []
    assert counted.is_error
    assert "No table was extracted" in counted.content


@pytest.mark.asyncio
async def test_a_table_gone_before_it_is_handed_back_is_reported_as_expired(model: ScriptedModel):
    model.script = [_ask_hander(HandPlan(deleted=True)), "Sorry."]
    assistant = _assistant()

    await _ask(assistant, "How many invoices?", str(ObjectId()))

    handed = _results(assistant)[0]
    assert handed.is_error
    assert "no longer stored" in handed.content
    assert _shown_tables(assistant) == []


@pytest.mark.asyncio
async def test_a_storage_error_on_the_owner_check_leaves_the_answer_text_and_the_run_answers(
    model: ScriptedModel, monkeypatch: pytest.MonkeyPatch
):
    async def refused(*_: Any) -> bool | None:
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "Access Denied"}}, "HeadObject")

    monkeypatch.setattr(ExtractionFileStore, "owned_by", staticmethod(refused))
    model.script = [_ask_hander(HandPlan(rows=6)), "Six invoices."]
    assistant = _assistant()

    await _ask(assistant, "How many invoices?", str(ObjectId()))

    handed = _results(assistant)[0]
    assert (handed.is_error, handed.content) == (False, "I extracted 6 invoice rows.")
    assert _shown_tables(assistant) == []
    assert assistant.get_event_of_class(LLMStopEvent).output_messages[-1].content == "Six invoices."


@pytest.mark.asyncio
async def test_a_table_gone_after_it_was_handed_back_is_reported_by_the_aggregation(model: ScriptedModel):
    def delete_then_aggregate(told: list[str]) -> list[Call]:
        table = next(
            observed for observed in assistant.observed_events if isinstance(observed.event, RecordsExtractedEvent)
        )
        _delete(table.event.file)
        return _aggregate(measures=[{"function": "count"}])

    model.script = [_ask_hander(HandPlan()), delete_then_aggregate]
    assistant = _assistant()

    await _ask(assistant, "How many invoices?", str(ObjectId()))

    counted = _results(assistant)[1]
    assert counted.is_error
    assert "expired" in counted.content


@pytest.mark.asyncio
async def test_a_sampled_table_is_aggregated_with_a_note_that_it_is_only_a_sample(model: ScriptedModel):
    model.script = [_ask_hander(HandPlan(rows=10, sample=True)), _aggregate(measures=[{"function": "count"}])]
    assistant = _assistant()

    await _ask(assistant, "How many invoices?", str(ObjectId()))

    counted = _results(assistant)[1]
    assert not counted.is_error
    assert "only a sample" in counted.content


@pytest.mark.asyncio
async def test_a_profile_that_disables_the_aggregation_is_neither_offered_it_nor_pointed_to_it(model: ScriptedModel):
    model.script = [_ask_hander(HandPlan()), "Done."]
    family = TableAskingAssistant.tool_set_offering(AGGREGATE_EXTRACTED_TABLE_TOOL).family_of(
        AGGREGATE_EXTRACTED_TABLE_TOOL
    )
    assistant = _assistant(ToolLoopConfig(disable_tools=True, disabled_tools=[family]))

    await _ask(assistant, "Extract the invoices.", str(ObjectId()))

    handed = _results(assistant)[0]
    assert AGGREGATE_EXTRACTED_TABLE_TOOL not in _offered(assistant)
    assert not handed.is_error
    assert "aggregate_extracted_table" not in handed.content
    assert len(_shown_tables(assistant)) == 1


@pytest.mark.asyncio
async def test_an_agent_that_hands_back_no_table_answers_as_before(model: ScriptedModel):
    model.script = [_ask_hander(HandPlan(stores=False)), "Done."]
    assistant = _assistant()

    await _ask(assistant, "Extract the invoices.", str(ObjectId()))

    handed = _results(assistant)[0]
    assert handed.content == "I extracted 6 invoice rows."
    assert _shown_tables(assistant) == []


@pytest.mark.asyncio
async def test_a_table_stored_for_a_user_outside_any_tenant_is_theirs_in_the_real_store():
    """No run here: a user without a tenant is offered no agent at all, so only the owner check is left to show."""
    user = _user(tenant=False)
    file = await ExtractionFileStore.put_table(
        str(ObjectId()), "invoices.csv", COLUMNS, HandPlan().rows_of(), owner=user
    )
    someone_else = user.model_copy(update={"id": str(ObjectId())})
    within_a_tenant = _user()

    try:
        owned = [await ExtractionFileStore.owned_by(file, who) for who in (user, someone_else, within_a_tenant)]
    finally:
        _delete(file)

    assert owned == [True, False, False]
