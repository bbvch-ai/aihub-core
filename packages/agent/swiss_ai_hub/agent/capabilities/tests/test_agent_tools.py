"""Agents as tools: the model is offered exactly the agents its user may use, calls one with a request, and gets its
answer, failure or silence back as the tool result."""

import json
import re
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from swiss_ai_hub.core.agents import AgentConfig, AgentRef
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.events import EventSpecs
from swiss_ai_hub.core.events.agent import (
    AgentInTheLoop,
    CronStartEvent,
    ExceptionEvent,
    HandedBackTable,
    LLMStopEvent,
    Message,
    RAGStartEvent,
    RAGSuccessStopEvent,
    RefusalReason,
    RefusalStopEvent,
    StartEvent,
    StopEvent,
    ToolCallApprovedEvent,
)
from swiss_ai_hub.core.generative_ai import ExtractedTableFile, ExtractedTableMarkup
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler
from swiss_ai_hub.core.requester import RequestFailedError
from swiss_ai_hub.core.rpc import CallableAgent, CallableStartEvent
from swiss_ai_hub.core.testing.auth_utils.test_identity import fake_user
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_choice import AgentToolChoice
from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_fields import AgentToolFields
from swiss_ai_hub.agent.capabilities.agent_tools.agent_tools import (
    AgentTools,
    answers_an_agent_call,
    asks_an_agent,
)
from swiss_ai_hub.agent.capabilities.agent_tools.agent_tools_config import AgentToolsConfig
from swiss_ai_hub.agent.capabilities.agent_tools.offered_agents import MAX_OFFERED_TOOLS, TOOL_NAME_LIMIT, OfferedAgents
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_entry import ExtractedTableEntry
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools import ExtractedTableTools
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_tables import ExtractedTables
from swiss_ai_hub.agent.capabilities.record_extraction.lost_tables import LostTables
from swiss_ai_hub.agent.capabilities.tests.test_record_extraction_capability import _Thread
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_rule import ToolApprovalRule
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approvals import ToolApprovals
from swiss_ai_hub.agent.capabilities.tool_loop.tool_availability import ToolAvailability
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop import ToolLoop
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_fields import ToolLoopFields
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions

T = LocaleHandler("en")
CALLER = AgentInstanceTopic(
    agent_class="UniversalAgent",
    agent_id="assistant",
    thread_id="thread",
    display_id="display",
    run_id="run",
    event_type="control_event",
    event_name="RunToolLoopEvent",
    event_id="event",
)


class _Context:
    def __init__(self, values: dict | None = None) -> None:
        self.values = dict(values or {})

    async def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)

    async def set(self, key: str, value: Any) -> None:
        self.values[key] = value

    async def pop(self, key: str, default: Any = None) -> Any:
        return self.values.pop(key, default)

    async def update(self, key: str, change: Callable[[Any], Any], default: Any = None) -> Any:
        self.values[key] = change(self.values.get(key, default))
        return self.values[key]


class _Access:
    def __init__(self, *allowed: tuple[str, str]) -> None:
        self.allowed = set(allowed)

    def has_access_to_agent(self, agent_class: str, agent_id: str) -> bool:
        return (agent_class, agent_id) in self.allowed


class _Agents:
    def __init__(self, *agents: CallableAgent) -> None:
        self.agents = list(agents)

    async def online_agents(self) -> list[CallableAgent]:
        return self.agents


class _SilentAgents:
    def __init__(self, failure: Exception | None = None) -> None:
        self.failure = failure or TimeoutError("NATS request to the callable agents timed out after 5.0s")

    async def online_agents(self) -> list[CallableAgent]:
        raise self.failure


class CallerConfig(AgentToolFields, AgentConfig):
    pass


class CallerAgent(Agent):
    tools = ToolLoop.over(AgentTools)


class ContractCheckEvent(StartEvent):
    """Checks one contract for a clause."""

    contract_number: int
    clause: str = "liability"


class ContractSummaryEvent(StartEvent):
    """Summarises one contract."""

    contract_number: int


class ContractCheckedEvent(StopEvent):
    clause_found: bool


def _agent(
    agent_class: str, agent_id: str, conversational: bool = True, start_events: list[EventSpecs] | None = None
) -> CallableAgent:
    """Start events as the API sends them, reduced by `CallableStartEvent.from_specs`."""
    return CallableAgent(
        agent_class=agent_class,
        agent_id=agent_id,
        name=LocaleString(en=f"{agent_id} agent"),
        description=LocaleString(en=f"Answers questions about {agent_id}."),
        is_conversational=conversational,
        start_events=[CallableStartEvent.from_specs(spec) for spec in start_events or []],
    )


def _tool(agent: CallableAgent, event_name: str | None = None) -> str:
    """The name the agent is offered under, which every run gives it alike."""
    return OfferedAgents._tool_name("ask_agent", agent, event_name)


LAW = _agent("RAGAgent", "law")
HR = _agent("RAGAgent", "hr")
IMAP = _agent("ImapAgent", "mailbox", conversational=False)
SELF = _agent("UniversalAgent", "assistant")
CONTRACTS = _agent(
    "ContractAgent",
    "contracts",
    conversational=False,
    start_events=[
        EventSpecs.from_event_class(ContractCheckEvent),
        EventSpecs.from_event_class(ContractSummaryEvent),
        EventSpecs.from_event_class(CronStartEvent),
    ],
)
SCHEDULED = _agent(
    "ReportAgent", "nightly", conversational=False, start_events=[EventSpecs.from_event_class(CronStartEvent)]
)
FILES = _agent("FilesAgent", "files", conversational=False, start_events=[EventSpecs.from_event_class(RAGStartEvent)])
CHECK_TOOL = _tool(CONTRACTS, "ContractCheckEvent")
LAW_TOOL = _tool(LAW)
HR_TOOL = _tool(HR)
TOOL_NAME_PATTERN = re.compile(rf"[a-zA-Z0-9_-]{{1,{TOOL_NAME_LIMIT}}}")


def _config(**settings: Any) -> CallerConfig:
    return CallerConfig(
        agent_class="UniversalAgent",
        agent_id="assistant",
        name=LocaleString(en="Assistant"),
        description=LocaleString(en="Assistant"),
        agent_tools=AgentToolsConfig(**settings),
    )


def _tool_context(config: CallerConfig, access: Any, run_context: _Context, *agents: CallableAgent) -> ToolContext:
    return ToolContext.model_construct(
        agent_config=config,
        displayer=MagicMock(),
        t=T,
        user=fake_user(),
        access=access,
        topic=CALLER,
        callable_agents=_Agents(*agents),
        run_context=run_context,
    )


class TestOffered:
    @pytest.mark.asyncio
    async def test_only_conversational_agents_the_user_may_use_are_offered_and_never_the_caller(self):
        run_context = _Context()
        access = _Access(("RAGAgent", "law"), ("ImapAgent", "mailbox"), ("UniversalAgent", "assistant"))

        definitions = await AgentTools.tool_definitions(
            _tool_context(_config(), access, run_context, LAW, HR, IMAP, SELF)
        )

        assert [definition.name for definition in definitions] == [LAW_TOOL]
        assert re.fullmatch(r"ask_agent__law_[0-9a-f]{8}", LAW_TOOL)
        assert "law agent" in definitions[0].description
        assert definitions[0].parameters["required"] == ["message"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("locale", "amount", "category"),
        [
            ("en", "the amount before discount", "the definition of each of its values"),
            ("de", "dem Betrag vor Rabatt", "die Definition jedes ihrer Werte"),
            ("fr", "le montant avant remise", "la définition de chacune de ses valeurs"),
            ("it", "l'importo prima dello sconto", "la definizione di ciascuno dei suoi valori"),
        ],
    )
    async def test_the_message_asks_for_the_exact_meaning_of_each_value(self, locale: str, amount: str, category: str):
        """Asked for "amount", an extraction agent returned prices before discount for some invoices and amounts after
        it for others; asked for "subscription or order" without a definition, it labelled one service both ways."""
        message = LocaleHandler(locale)("agent.agent_tools.tool.message")

        assert amount in message
        assert category in message

    @pytest.mark.asyncio
    async def test_a_token_scope_withholds_the_agents_it_does_not_name(self):
        """The offer is narrowed by the injected checker, which holds the scope of the API token behind the run, so
        the model of a scoped run is never offered an agent its delegation would be refused (#2653)."""
        access = AccessChecker(
            ["aihub.user.>"],
            tenant_access_rules=["aihub.user.>"],
            scope_access_rules=["aihub.user.agent.UniversalAgent.assistant", "aihub.user.agent.RAGAgent.law"],
        )

        definitions = await AgentTools.tool_definitions(_tool_context(_config(), access, _Context(), LAW, HR))

        assert [definition.name for definition in definitions] == [LAW_TOOL]

    @pytest.mark.asyncio
    async def test_a_profile_listing_its_agents_offers_only_those(self):
        access = _Access(("RAGAgent", "law"), ("RAGAgent", "hr"))
        config = _config(
            only_listed=True, agents=[AgentToolChoice(agent=AgentRef(agent_class="RAGAgent", agent_id="hr"))]
        )

        definitions = await AgentTools.tool_definitions(_tool_context(config, access, _Context(), LAW, HR))

        assert [definition.name for definition in definitions] == [HR_TOOL]

    @pytest.mark.asyncio
    async def test_a_large_catalogue_is_cut_with_the_listed_agents_kept(self):
        """Every tool's schema is in each prompt, and providers refuse more than 128 tools in one request."""
        many = [_agent("RAGAgent", f"a{number:02d}") for number in range(MAX_OFFERED_TOOLS + 5)]
        access = _Access(*((agent.agent_class, agent.agent_id) for agent in many))
        last = AgentRef(agent_class="RAGAgent", agent_id=many[-1].agent_id)
        config = _config(agents=[AgentToolChoice(agent=last)])

        definitions = await AgentTools.tool_definitions(_tool_context(config, access, _Context(), *many))

        assert len(definitions) == MAX_OFFERED_TOOLS
        assert definitions[0].name == _tool(many[-1])

    @pytest.mark.asyncio
    async def test_a_profile_without_the_setting_or_a_run_without_a_user_offers_none(self):
        access = _Access(("RAGAgent", "law"))
        off = CallerConfig(
            agent_class="UniversalAgent",
            agent_id="assistant",
            name=LocaleString(en="A"),
            description=LocaleString(en="A"),
        )

        assert await AgentTools.tool_definitions(_tool_context(off, access, _Context(), LAW)) == []
        assert await AgentTools.tool_definitions(_tool_context(_config(), None, _Context(), LAW)) == []

    @pytest.mark.asyncio
    async def test_a_run_at_the_end_of_a_chain_of_delegations_offers_none(self):
        run_context = _Context({"delegated_by": {"depth": 2}})

        definitions = await AgentTools.tool_definitions(
            _tool_context(_config(), _Access(("RAGAgent", "law")), run_context, LAW)
        )

        assert definitions == []

    def test_long_ids_keep_names_within_the_limit_and_apart(self):
        """Ids that differ only past the cut still get names of their own: the hash is never cut off."""
        prefix = "x" * 80
        agents = [
            _agent("RAGAgent", f"{prefix}a"),
            _agent("RAGAgent", f"{prefix}b"),
            _agent("ContractAgent", f"{prefix}ä", start_events=[EventSpecs.from_event_class(ContractCheckEvent)]),
        ]
        access = _Access(*((agent.agent_class, agent.agent_id) for agent in agents))

        chosen = OfferedAgents.choose(agents, AgentToolsConfig(), access, CALLER, "ask_agent")

        names = [offer.offered.tool_name for offer in chosen]
        assert len(names) == 4
        assert len(set(names)) == 4
        assert all(TOOL_NAME_PATTERN.fullmatch(name) for name in names)

    def test_agents_sharing_an_id_get_names_of_their_own_in_every_offer(self):
        """A name passing to another agent would carry its approvals, declines and rules over to it."""
        rag, universal = _agent("RAGAgent", "legal"), _agent("UniversalAgent", "legal")
        access = _Access(("RAGAgent", "legal"), ("UniversalAgent", "legal"))

        both = OfferedAgents.choose([universal, rag], AgentToolsConfig(), access, CALLER, "ask_agent")
        alone = OfferedAgents.choose([universal], AgentToolsConfig(), access, CALLER, "ask_agent")

        names = {offer.offered.agent_class: offer.offered.tool_name for offer in both}
        assert names["RAGAgent"] != names["UniversalAgent"]
        assert [offer.offered.tool_name for offer in alone] == [names["UniversalAgent"]]

    def test_two_targets_under_one_name_stop_the_offer(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(OfferedAgents, "_hash", staticmethod(lambda target: "00000000"))
        rag, universal = _agent("RAGAgent", "legal"), _agent("UniversalAgent", "legal")
        access = _Access(("RAGAgent", "legal"), ("UniversalAgent", "legal"))

        with pytest.raises(ValueError, match="RAGAgent/legal.*UniversalAgent/legal"):
            OfferedAgents.choose([rag, universal], AgentToolsConfig(), access, CALLER, "ask_agent")

    @pytest.mark.asyncio
    async def test_each_agent_is_labelled_by_its_name_and_approved_by_its_own_policy(self):
        run_context = _Context()
        config = _config(
            default_approval=ToolApprovalPolicy.NEVER,
            agents=[
                AgentToolChoice(
                    agent=AgentRef(agent_class="RAGAgent", agent_id="law"), approval=ToolApprovalPolicy.EVERY_CALL
                )
            ],
        )
        await AgentTools.tool_definitions(
            _tool_context(config, _Access(("RAGAgent", "law"), ("RAGAgent", "hr")), run_context, LAW, HR)
        )

        law = await CallerAgent.tools.options_in_run(LAW_TOOL, run_context)
        hr = await CallerAgent.tools.options_in_run(HR_TOOL, run_context)

        assert law.label_in(LAW_TOOL, "en") == "law agent (RAGAgent/law)"
        assert law.default_approval == ToolApprovalPolicy.EVERY_CALL
        assert hr.default_approval == ToolApprovalPolicy.NEVER
        assert law.summary_in({"message": "Is it legal?"}, "en") == "Ask law agent (RAGAgent/law): Is it legal?"
        assert not law.list_arguments

    @pytest.mark.asyncio
    @pytest.mark.parametrize("failure", [TimeoutError("no answer"), RequestFailedError("database is down")])
    async def test_an_api_that_does_not_list_the_agents_costs_the_turn_its_agent_tools_only(self, failure: Exception):
        context = _tool_context(_config(), _Access(("RAGAgent", "law")), _Context(), LAW)
        context.callable_agents = _SilentAgents(failure)

        assert await AgentTools.tool_definitions(context) == []
        assert context.unreachable_tools == ["ask_agent"]

    @pytest.mark.asyncio
    async def test_the_model_is_told_the_agents_are_unreachable_and_not_turned_off(self):
        run_context = _Context()
        context = _tool_context(_config(), _Access(("RAGAgent", "law")), run_context, LAW)
        context.callable_agents = _SilentAgents()
        loop = SimpleNamespace(tool_loop=ToolLoopConfig())

        offered, withheld = await ToolLoop._offered(
            CallerAgent(), CallerAgent.tools.run([]), loop, context, run_context
        )

        assert offered == []
        assert withheld.by_profile == []
        assert "- Ask an Agent: switched on, but its service did not answer" in withheld.note(T)

    @pytest.mark.asyncio
    async def test_unreachable_agents_stay_unmentioned_when_the_call_did_not_ask_for_them(self):
        run_context = _Context()
        context = _tool_context(_config(), _Access(("RAGAgent", "law")), run_context, LAW)
        context.callable_agents = _SilentAgents()
        loop = SimpleNamespace(tool_loop=ToolLoopConfig())
        request = CallerAgent.tools.run([]).model_copy(update={"tools": []})

        _, withheld = await ToolLoop._offered(CallerAgent(), request, loop, context, run_context)

        assert withheld.note(T) is None


class TestFamilyInTheLoop:
    def test_a_member_belongs_to_the_set_offering_its_family(self):
        assert CallerAgent.tool_set_offering(LAW_TOOL) is CallerAgent.tools
        assert CallerAgent.tools.kind(LAW_TOOL) == "capability"
        assert CallerAgent.tools.family_of(LAW_TOOL) == "ask_agent"
        assert CallerAgent.tool_set_offering("ask_agentlaw") is None

    @pytest.mark.asyncio
    async def test_disabling_the_family_withholds_every_member(self):
        config = ToolLoopConfig(disabled_tools=["ask_agent"], disable_tools=True)

        allowed = await ToolAvailability.allows(LAW_TOOL, CallerAgent.tools, config, _Context(), CallerAgent)

        assert allowed is False


class TestApproval:
    @pytest.mark.parametrize(
        ("family_rule", "member_default", "expected"),
        [
            ("never", "every_call", "every_call"),
            ("every_call", "never", "every_call"),
            ("once_per_thread", "once_per_run", "once_per_run"),
        ],
    )
    def test_a_rule_on_the_family_never_loosens_a_member_s_own_policy(self, family_rule, member_default, expected):
        config = ToolLoopConfig(approvals=[ToolApprovalRule(tool="ask_agent", policy=family_rule)])
        options = ToolOptions(label=LocaleString(en="Law"), default_approval=member_default)

        assert ToolApprovals.policy(LAW_TOOL, options, config, family="ask_agent") == expected

    def test_a_rule_naming_the_member_itself_still_decides(self):
        config = ToolLoopConfig(approvals=[ToolApprovalRule(tool=LAW_TOOL, policy="never")])
        options = ToolOptions(label=LocaleString(en="Law"), default_approval="every_call")

        assert ToolApprovals.policy(LAW_TOOL, options, config, family="ask_agent") == "never"

    def test_an_unlisted_agent_s_typed_start_events_ask_on_every_call_and_its_chat_does_not(self):
        access = _Access(("ContractAgent", "contracts"))
        chatting = CONTRACTS.model_copy(update={"is_conversational": True})

        offers = OfferedAgents.choose([chatting], AgentToolsConfig(), access, CALLER, "ask_agent")

        assert {offer.offered.tool_name: offer.offered.approval for offer in offers} == {
            _tool(CONTRACTS): "never",
            CHECK_TOOL: "every_call",
            _tool(CONTRACTS, "ContractSummaryEvent"): "every_call",
        }

    def test_listing_the_agent_lets_its_own_policy_cover_its_typed_start_events(self):
        access = _Access(("ContractAgent", "contracts"))
        contracts = AgentRef(agent_class="ContractAgent", agent_id="contracts")
        config = AgentToolsConfig(agents=[AgentToolChoice(agent=contracts, approval="never")])

        offers = OfferedAgents.choose([CONTRACTS], config, access, CALLER, "ask_agent")

        assert {offer.offered.approval for offer in offers} == {"never"}

    @pytest.mark.asyncio
    async def test_an_approval_for_one_agent_never_lets_another_sharing_its_id_run_unasked(self):
        rag, universal = _agent("RAGAgent", "legal"), _agent("UniversalAgent", "legal")
        config = _config(default_approval=ToolApprovalPolicy.ONCE_PER_THREAD)
        loop, thread_context, user = ToolLoopConfig(), _Context(), fake_user()
        first_run, second_run = _Context(), _Context()
        both = _Access(("RAGAgent", "legal"), ("UniversalAgent", "legal"))
        await AgentTools.tool_definitions(_tool_context(config, both, first_run, rag, universal))
        approved = await CallerAgent.tools.options_in_run(_tool(rag), first_run)
        await ToolApprovals.remember(_tool(rag), approved, loop, first_run, thread_context, user, family="ask_agent")

        only_universal = _Access(("UniversalAgent", "legal"))
        [offered] = await AgentTools.tool_definitions(_tool_context(config, only_universal, second_run, rag, universal))
        options = await CallerAgent.tools.options_in_run(offered.name, second_run)

        assert await ToolApprovals.needs_approval(
            offered.name, options, loop, second_run, thread_context, user, family="ask_agent"
        )
        assert not await ToolApprovals.needs_approval(
            _tool(rag), approved, loop, second_run, thread_context, user, family="ask_agent"
        )


class TestCall:
    @pytest.mark.asyncio
    async def test_a_call_starts_the_offered_agent_for_the_asking_user_on_its_own_thread(self):
        run_context = _Context()
        config = _config(timeout_seconds=60)
        await AgentTools.tool_definitions(_tool_context(config, _Access(("RAGAgent", "law")), run_context, LAW))
        call = ToolCallApprovedEvent(
            tool_call_id="call-1", name=LAW_TOOL, arguments={"message": "Is it legal?"}, kind="capability"
        )

        request = await AgentTools.ask_agent_step(CallerAgent(), call, config, run_context, T, fake_user())

        assert request.is_aitl_request_event
        assert (request.other_agent_topic.agent_class, request.other_agent_topic.agent_id) == ("RAGAgent", "law")
        assert request.tool_call_id == "call-1"
        assert request.timeout_seconds == 60
        assert request.max_timeout_seconds == 600
        assert not request.share_thread_id
        assert not request.share_display_id
        assert request.start_event.user.id == fake_user().id
        assert request.start_event.messages[-1].content == "Is it legal?"

    @pytest.mark.asyncio
    async def test_an_agent_that_was_not_offered_is_never_called(self):
        call = ToolCallApprovedEvent(
            tool_call_id="call-1", name=HR_TOOL, arguments={"message": "Salary?"}, kind="capability"
        )

        result = await AgentTools.ask_agent_step(CallerAgent(), call, _config(), _Context(), T, fake_user())

        assert result.is_error
        assert result.tool_call_id == "call-1"

    @pytest.mark.asyncio
    async def test_a_call_to_the_bare_family_name_is_answered_as_not_offered(self):
        call = ToolCallApprovedEvent(
            tool_call_id="call-1", name="ask_agent", arguments={"message": "Anyone?"}, kind="capability"
        )

        assert await asks_an_agent(call)
        result = await AgentTools.ask_agent_step(CallerAgent(), call, _config(), _Context(), T, fake_user())

        assert (result.tool_call_id, result.is_error, result.content) == (
            "call-1",
            True,
            T("agent.agent_tools.result.not_offered"),
        )

    @pytest.mark.asyncio
    async def test_a_name_from_an_earlier_offer_reaches_nothing_once_its_agent_is_gone(self):
        """A model repeating a name from the conversation's history gets no agent but the ones offered now."""
        run_context, config = _Context(), _config()
        await AgentTools.tool_definitions(
            _tool_context(config, _Access(("RAGAgent", "law"), ("RAGAgent", "hr")), run_context, LAW, HR)
        )
        await AgentTools.tool_definitions(_tool_context(config, _Access(("RAGAgent", "hr")), run_context, LAW, HR))
        call = ToolCallApprovedEvent(
            tool_call_id="call-1", name=LAW_TOOL, arguments={"message": "Is it legal?"}, kind="capability"
        )

        result = await AgentTools.ask_agent_step(CallerAgent(), call, config, run_context, T, fake_user())

        assert result.is_error
        assert result.content == T("agent.agent_tools.result.not_offered")


class TestAnswer:
    async def _pending(self) -> tuple[_Context, str]:
        run_context = _Context()
        config = _config(timeout_seconds=30)
        await AgentTools.tool_definitions(_tool_context(config, _Access(("RAGAgent", "law")), run_context, LAW))
        call = ToolCallApprovedEvent(
            tool_call_id="call-1", name=LAW_TOOL, arguments={"message": "Is it legal?"}, kind="capability"
        )
        request = await AgentTools.ask_agent_step(CallerAgent(), call, config, run_context, T, fake_user())
        return run_context, request.event_id

    @pytest.mark.asyncio
    async def test_the_agent_s_answer_text_is_the_tool_result(self):
        run_context, request_event_id = await self._pending()
        answer = AgentInTheLoop.response(
            stop_event=RAGSuccessStopEvent(answer="Yes."), request_event_id=request_event_id
        )

        assert await answers_an_agent_call(answer, run_context)
        result = await _answered(answer, run_context)

        assert (result.tool_call_id, result.name, result.content, result.is_error) == (
            "call-1",
            LAW_TOOL,
            "Yes.",
            False,
        )

    @pytest.mark.asyncio
    async def test_an_agent_that_could_not_start_is_reported_as_temporarily_unavailable(self):
        context, request = await self._pending()
        failure = AgentInTheLoop.exception(
            exception_event=ExceptionEvent(message="no answer from db-internal", http_status_code=503),
            request_event_id=request,
        )

        result = await _answered(failure, context)

        assert result.is_error
        assert result.content == T("agent.agent_tools.result.unavailable")

    @pytest.mark.asyncio
    async def test_a_failure_or_a_timeout_comes_back_as_an_error_and_the_run_continues(self):
        failing_context, failing_request = await self._pending()
        silent_context, silent_request = await self._pending()
        failure = AgentInTheLoop.exception(
            exception_event=ExceptionEvent(message="boom at db-internal:27017"), request_event_id=failing_request
        )
        timeout = AgentInTheLoop.timeout(request_event_id=silent_request, timeout_seconds=30)

        failed = await _answered(failure, failing_context)
        silent = await _answered(timeout, silent_context)

        assert failed.is_error
        assert failed.content == T("agent.agent_tools.result.failed")
        assert "db-internal" not in failed.content
        assert silent.is_error
        assert "30 s" in silent.content
        assert "law agent" in silent.content

    @pytest.mark.asyncio
    async def test_a_maximum_reached_says_so_and_names_the_agent(self):
        run_context, request_event_id = await self._pending()
        timeout = AgentInTheLoop.timeout(request_event_id=request_event_id, timeout_seconds=30, max_timeout_seconds=600)

        result = await _answered(timeout, run_context)

        assert result.is_error
        assert "10 minutes" in result.content
        assert "law agent" in result.content

    def test_the_longest_wait_never_shortens_the_wait_a_profile_was_saved_with(self):
        assert AgentToolsConfig(timeout_seconds=900).max_timeout_seconds == 900
        assert AgentToolsConfig(timeout_seconds=180, max_wait_minutes=60).max_timeout_seconds == 3600

    @pytest.mark.asyncio
    async def test_a_second_answer_to_the_same_call_finds_nothing_to_answer(self):
        run_context, request_event_id = await self._pending()
        answer = AgentInTheLoop.response(
            stop_event=RAGSuccessStopEvent(answer="Yes."), request_event_id=request_event_id
        )

        await _answered(answer, run_context)

        assert not await answers_an_agent_call(answer, run_context)

    @pytest.mark.asyncio
    async def test_of_two_copies_of_one_answer_handled_at_once_only_the_first_is_answered(self):
        run_context, request_event_id = await self._pending()
        answer = AgentInTheLoop.response(
            stop_event=RAGSuccessStopEvent(answer="Yes."), request_event_id=request_event_id
        )
        assert await answers_an_agent_call(answer, run_context)

        first = await _answered(answer, run_context)
        second = await _answered(answer, run_context)

        assert (first.content, second) == ("Yes.", None)

    @pytest.mark.asyncio
    async def test_answers_to_other_delegations_are_left_alone(self):
        answer = AgentInTheLoop.response(stop_event=RAGSuccessStopEvent(answer="Yes."), request_event_id="other")

        assert not await answers_an_agent_call(answer, _Context())

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "output_messages",
        [[Message(role="assistant", contents=[])], [Message.from_string(role="assistant", content="")], [], None],
        ids=["textless", "empty-text", "no-messages", "none"],
    )
    async def test_an_llm_run_without_answer_text_hands_back_none_of_its_prompt(self, output_messages):
        run_context, request_event_id = await self._pending()
        stop = LLMStopEvent(
            input_messages=[
                Message.from_string(role="system", content="SECRET-SYSTEM-PROMPT"),
                Message.from_string(role="user", content="Is it legal?"),
            ],
            output_messages=output_messages,
            prompt_template_variables={"context": "SECRET-RETRIEVED-CONTEXT"},
            invocation_parameters={"api_base": "http://internal-gateway:4000"},
            tools=[{"type": "function", "function": {"name": "internal_admin_tool"}}],
            chat_model_name="internal-model",
        )
        answer = AgentInTheLoop.response(stop_event=stop, request_event_id=request_event_id)

        result = await _answered(answer, run_context)

        assert (result.is_error, result.content) == (True, T("agent.agent_tools.result.empty"))

    @pytest.mark.asyncio
    async def test_a_refusal_without_answer_text_hands_back_only_its_reason(self):
        run_context, request_event_id = await self._pending()
        refusal = RefusalStopEvent(
            reason=RefusalReason.INPUT_TOO_LARGE,
            input_messages=[Message.from_string(role="system", content="SECRET-SYSTEM-PROMPT")],
        )
        answer = AgentInTheLoop.response(stop_event=refusal, request_event_id=request_event_id)

        result = await _answered(answer, run_context)

        assert (result.is_error, result.content) == (
            False,
            f'{{"structured_output": null, "reason": "{RefusalReason.INPUT_TOO_LARGE.value}"}}',
        )

    @pytest.mark.asyncio
    async def test_a_refusal_with_text_hands_back_its_reason_and_its_answer(self):
        run_context, request_event_id = await self._pending()
        sentence = "Aucun ticket de ALPHA ne correspond à votre demande."
        refusal = RefusalStopEvent(
            reason=RefusalReason.NO_MATCHES,
            input_messages=[Message.from_string(role="system", content="SECRET-SYSTEM-PROMPT")],
            output_messages=[Message.from_string(role="assistant", content=sentence)],
        )
        answer = AgentInTheLoop.response(stop_event=refusal, request_event_id=request_event_id)

        result = await _answered(answer, run_context)

        assert result.is_error is False
        assert json.loads(result.content) == {"reason": "no_matches", "answer": sentence}
        assert "à votre demande" in result.content
        assert "SECRET" not in result.content

    @pytest.mark.asyncio
    async def test_an_answer_with_notes_hands_them_back_labelled_as_not_yet_shown(self):
        run_context, request_event_id = await self._pending()
        stop = LLMStopEvent(output_messages=[Message.from_string(role="assistant", content="Yes.")], notes=NOTES)
        answer = AgentInTheLoop.response(stop_event=stop, request_event_id=request_event_id)

        result = await _answered(answer, run_context)

        assert result.content == "Yes.\n\n" + T("agent.agent_tools.result.notes") + "\n" + "\n".join(NOTES)

    @pytest.mark.asyncio
    async def test_an_answer_in_a_schema_with_notes_hands_back_the_json_alone(self):
        run_context, request_event_id = await self._pending()
        stop = LLMStopEvent(
            output_messages=[Message.from_string(role="assistant", content='{"count": 3}')],
            structured_output={"count": 3},
            notes=NOTES,
        )
        answer = AgentInTheLoop.response(stop_event=stop, request_event_id=request_event_id)

        result = await _answered(answer, run_context)

        assert result.content == '{"count": 3}'

    @pytest.mark.asyncio
    async def test_a_refusal_with_notes_hands_back_its_reason_and_its_sentence_then_the_notes(self):
        run_context, request_event_id = await self._pending()
        sentence = "No ALPHA ticket matches the request."
        refusal = RefusalStopEvent(
            reason=RefusalReason.NO_MATCHES,
            output_messages=[Message.from_string(role="assistant", content=sentence)],
            notes=NOTES,
        )
        answer = AgentInTheLoop.response(stop_event=refusal, request_event_id=request_event_id)

        result = await _answered(answer, run_context)

        labelled = T("agent.agent_tools.result.notes") + "\n" + "\n".join(NOTES)
        assert json.loads(result.content) == {"reason": "no_matches", "answer": f"{sentence}\n\n{labelled}"}

    @pytest.mark.asyncio
    async def test_a_refusal_with_notes_and_no_text_hands_back_the_labelled_notes_alone(self):
        run_context, request_event_id = await self._pending()
        refusal = RefusalStopEvent(reason=RefusalReason.NO_MATCHES, notes=NOTES)
        answer = AgentInTheLoop.response(stop_event=refusal, request_event_id=request_event_id)

        result = await _answered(answer, run_context)

        labelled = T("agent.agent_tools.result.notes") + "\n" + "\n".join(NOTES)
        assert json.loads(result.content) == {"reason": "no_matches", "answer": labelled}
        assert "notes" not in AgentTools._typed_result(refusal)


NOTES = ["The query read “defects” as the issue type Bug.", "This answer did not read the tickets' comments."]


class TableCallerConfig(ToolLoopFields, AgentToolFields, AgentConfig):
    pass


class TableCallerAgent(Agent):
    tools = ToolLoop.over(ExtractedTableTools, AgentTools)


ROWS = "\n".join(f"| invoice-{index}.pdf | {index * 10} |" for index in range(200))
TABLE = ExtractedTableMarkup.wrap(f"| File | Amount |\n| --- | --- |\n{ROWS}", 200)
HANDED = HandedBackTable(
    extraction_id="x9",
    columns=["File", "Amount"],
    table=TABLE,
    file=ExtractedTableFile(
        bucket="agent-files", key="record-extraction/x9/invoices.csv", filename="invoices.csv", size=9, row_count=450
    ),
    summary="450 rows from 450 invoices.",
    sums="Amount: 1234500",
    file_count=450,
    row_count=200,
    total_row_count=450,
)
OWNED_BY = "swiss_ai_hub.agent.capabilities.agent_tools.handed_back_tables.ExtractionFileStore.owned_by"


def _table_caller_config() -> TableCallerConfig:
    return TableCallerConfig(
        agent_class="UniversalAgent",
        agent_id="assistant",
        name=LocaleString(en="Assistant"),
        description=LocaleString(en="Assistant"),
        agent_tools=AgentToolsConfig(),
    )


async def _answered(
    outcome: Any,
    run_context: _Context,
    user: Any = None,
    thread: _Thread | None = None,
    displayer: Any = None,
    agent: Agent | None = None,
    config: AgentConfig | None = None,
) -> Any:
    return await AgentTools.agent_answered_step(
        agent or CallerAgent(),
        outcome,
        run_context,
        thread or _Thread(),
        config or _config(),
        displayer or AsyncMock(),
        T,
        user,
    )


class TestHandedBackTable:
    """A table the asked agent extracted is the caller's own: its model reads the beginning, never the whole table,
    and computes over the stored file."""

    async def _answer(self) -> tuple[_Context, Any]:
        run_context, request_event_id = await TestAnswer()._pending()
        stop = LLMStopEvent(
            output_messages=[Message.from_string(role="assistant", content=f"{TABLE}\n\n{HANDED.summary}")],
            handed_back_table=HANDED,
        )
        return run_context, AgentInTheLoop.response(stop_event=stop, request_event_id=request_event_id)

    @pytest.mark.asyncio
    async def test_the_model_reads_the_summary_and_the_beginning_while_the_user_sees_the_table(self):
        run_context, answer = await self._answer()
        displayer = AsyncMock()

        with patch(OWNED_BY, AsyncMock(return_value=True)) as owned_by:
            result = await _answered(answer, run_context, user=fake_user(), displayer=displayer)

        owned_by.assert_awaited_once_with(HANDED.file, fake_user())
        assert (result.tool_call_id, result.name, result.is_error) == ("call-1", LAW_TOOL, False)
        assert HANDED.summary in result.content
        assert "invoice-0.pdf" in result.content
        assert "invoice-199.pdf" not in result.content
        assert "invoices.csv" in result.content
        shown = displayer.display_event.await_args.args[0]
        assert (shown.tool_call_id, shown.file, shown.table) == ("call-1", HANDED.file, TABLE)

    @pytest.mark.asyncio
    async def test_a_caller_that_can_aggregate_keeps_the_table_for_later_turns(self):
        run_context, answer = await self._answer()
        thread = _Thread()

        with patch(OWNED_BY, AsyncMock(return_value=True)):
            result = await _answered(
                answer,
                run_context,
                user=fake_user(),
                thread=thread,
                agent=TableCallerAgent(),
                config=_table_caller_config(),
            )

        kept = await ExtractedTables.load(thread, "assistant")
        assert [(entry.extraction_id, entry.file) for entry in kept] == [("x9", HANDED.file)]
        assert "aggregate_extracted_table with table x9" in result.content
        assert "1234500" not in result.content

    @pytest.mark.asyncio
    async def test_a_table_handed_back_in_place_of_a_lost_one_is_said_to_be_new(self):
        run_context, answer = await self._answer()
        lost = ExtractedTableEntry(extraction_id="old", file=HANDED.file, locale="en")
        await LostTables.add(run_context, lost)

        with patch(OWNED_BY, AsyncMock(return_value=True)):
            result = await _answered(answer, run_context, user=fake_user())

        assert f"the earlier table invoices.csv ({HANDED.file.row_count} rows) is gone" in result.content

    @pytest.mark.asyncio
    async def test_a_caller_without_the_aggregation_tool_is_not_sent_to_it(self):
        run_context, answer = await self._answer()
        thread = _Thread()

        with patch(OWNED_BY, AsyncMock(return_value=True)):
            result = await _answered(answer, run_context, user=fake_user(), thread=thread)

        assert thread.values == {}
        assert "aggregate_extracted_table" not in result.content
        assert "1234500" in result.content

    @pytest.mark.asyncio
    async def test_a_table_stored_for_someone_else_is_not_taken(self):
        run_context, answer = await self._answer()
        thread, displayer = _Thread(), AsyncMock()

        with patch(OWNED_BY, AsyncMock(return_value=False)):
            result = await _answered(
                answer,
                run_context,
                user=fake_user(),
                thread=thread,
                displayer=displayer,
                agent=TableCallerAgent(),
                config=_table_caller_config(),
            )

        assert result.content == f"{TABLE}\n\n{HANDED.summary}"
        assert thread.values == {}
        displayer.display_event.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_run_without_a_user_takes_no_table(self):
        run_context, answer = await self._answer()

        with patch(OWNED_BY, AsyncMock()) as owned_by:
            result = await _answered(answer, run_context)

        owned_by.assert_not_awaited()
        assert result.content == f"{TABLE}\n\n{HANDED.summary}"

    @pytest.mark.asyncio
    async def test_an_expired_table_is_reported_as_expired(self):
        run_context, answer = await self._answer()

        with patch(OWNED_BY, AsyncMock(return_value=None)):
            result = await _answered(answer, run_context, user=fake_user())

        assert (result.is_error, result.content) == (True, T("agent.agent_tools.result.table_expired"))

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "failure",
        [
            ClientError({"Error": {"Code": "AccessDenied"}}, "HeadObject"),
            ClientError({"Error": {"Code": "500"}}, "HeadObject"),
            EndpointConnectionError(endpoint_url="http://seaweedfs-s3:8333"),
        ],
    )
    async def test_a_storage_that_cannot_say_whose_the_table_is_leaves_the_answer_text(self, failure: Exception):
        run_context, answer = await self._answer()
        thread, displayer = _Thread(), AsyncMock()

        with patch(OWNED_BY, AsyncMock(side_effect=failure)):
            result = await _answered(
                answer,
                run_context,
                user=fake_user(),
                thread=thread,
                displayer=displayer,
                agent=TableCallerAgent(),
                config=_table_caller_config(),
            )

        assert (result.tool_call_id, result.is_error) == ("call-1", False)
        assert result.content == f"{TABLE}\n\n{HANDED.summary}"
        assert thread.values == {}
        displayer.display_event.assert_not_awaited()


class TestStructured:
    async def _offered(self, *agents: CallableAgent) -> tuple[_Context, list]:
        run_context = _Context()
        access = _Access(*((agent.agent_class, agent.agent_id) for agent in agents))
        definitions = await AgentTools.tool_definitions(_tool_context(_config(), access, run_context, *agents))
        return run_context, definitions

    async def _call(self, arguments: dict[str, Any], tool_name: str = CHECK_TOOL, agent: CallableAgent = CONTRACTS):
        run_context, _ = await self._offered(agent)
        call = ToolCallApprovedEvent(tool_call_id="call-1", name=tool_name, arguments=arguments, kind="capability")
        return await AgentTools.ask_agent_step(CallerAgent(), call, _config(), run_context, T, fake_user())

    @pytest.mark.asyncio
    async def test_each_start_event_is_a_tool_of_its_own_taking_its_published_inputs(self):
        _, definitions = await self._offered(CONTRACTS)

        assert [definition.name for definition in definitions] == [CHECK_TOOL, _tool(CONTRACTS, "ContractSummaryEvent")]
        check = definitions[0]
        assert check.parameters["required"] == ["contract_number"]
        assert {"event_id", "user", "locale", "delegated_by", "agent_config"}.isdisjoint(check.parameters["properties"])
        assert "Checks one contract for a clause." in check.description

    @pytest.mark.asyncio
    async def test_an_agent_that_only_starts_on_a_schedule_or_takes_files_inline_is_never_offered(self):
        _, definitions = await self._offered(SCHEDULED, FILES)

        assert definitions == []

    @pytest.mark.asyncio
    async def test_inputs_that_do_not_fit_never_start_the_agent_and_name_the_fields(self):
        wrong_type = await self._call({"contract_number": "seven"})
        missing = await self._call({"clause": "termination"})

        assert wrong_type.is_error
        assert "contract_number" in wrong_type.content
        assert missing.is_error
        assert "contract_number" in missing.content

    @pytest.mark.asyncio
    async def test_valid_inputs_start_the_typed_event_for_the_asking_user_and_nothing_the_server_fills_in(self):
        request = await self._call(
            {
                "contract_number": 7,
                "event_id": "chosen-by-the-model",
                "delegated_by": {"depth": 1},
                "agent_config": {"agent_id": "other"},
            }
        )

        event = request.start_event
        assert isinstance(event, ContractCheckEvent)
        assert (event.contract_number, event.clause) == (7, "liability")
        assert event.user.id == fake_user().id
        assert event.event_id != "chosen-by-the-model"
        assert event.delegated_by is None
        assert "agent_config" not in event.model_dump()

    @pytest.mark.asyncio
    async def test_an_event_class_the_asking_agent_lacks_is_sent_under_its_own_name(self):
        remote = EventSpecs.from_event_class(ContractSummaryEvent).model_copy(update={"event_name": "RemoteOnlyEvent"})
        agent = _agent("RemoteAgent", "remote", conversational=False, start_events=[remote])

        request = await self._call({"contract_number": 3}, _tool(agent, "RemoteOnlyEvent"), agent)

        assert request.start_event.event_name == "RemoteOnlyEvent"
        assert request.start_event.model_dump()["contract_number"] == 3

    @pytest.mark.asyncio
    async def test_the_approval_names_the_agent_and_the_event_it_starts_and_lists_every_input(self):
        """The user approves what is sent, not only where: an unlisted agent's typed call is asked for on every call."""
        run_context, _ = await self._offered(CONTRACTS)

        options = await CallerAgent.tools.options_in_run(CHECK_TOOL, run_context)

        assert options.summary_in({"contract_number": 7, "clause": "liability"}, "en") == (
            "Start contracts agent (ContractAgent/contracts) with ContractCheckEvent\n"
            "- contract_number: 7\n"
            "- clause: liability"
        )

    @pytest.mark.asyncio
    async def test_a_typed_result_without_answer_text_comes_back_as_its_json(self):
        run_context, _ = await self._offered(CONTRACTS)
        call = ToolCallApprovedEvent(
            tool_call_id="call-1", name=CHECK_TOOL, arguments={"contract_number": 7}, kind="capability"
        )
        request = await AgentTools.ask_agent_step(CallerAgent(), call, _config(), run_context, T, fake_user())
        answer = AgentInTheLoop.response(
            stop_event=ContractCheckedEvent(clause_found=True), request_event_id=request.event_id
        )

        result = await _answered(answer, run_context)

        assert (result.is_error, result.content) == (False, '{"clause_found": true}')
