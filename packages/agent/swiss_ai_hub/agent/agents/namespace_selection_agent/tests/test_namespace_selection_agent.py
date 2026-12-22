"""Tests for NamespaceSelectionAgent.

These tests verify the NamespaceSelectionAgent components work correctly.
Note: Full integration tests require Redis, NATS, and MongoDB infrastructure.
"""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import get_args
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml
from mongoengine import DoesNotExist
from pydantic import ValidationError
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.events.agent import NoticeKind, StopEvent
from swiss_ai_hub.core.generative_ai import KnowledgeCollectionLabel
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.persistence import BucketEntity, NamespaceEntity
from swiss_ai_hub.core.testing.auth_utils.test_identity import fake_user

import swiss_ai_hub.agent
from swiss_ai_hub.agent.agents.namespace_selection_agent.configs import NamespaceSelectionAgentConfig
from swiss_ai_hub.agent.agents.namespace_selection_agent.events import (
    DetermineNamespacesEvent,
    FollowUpQuestionHitl,
    NamespaceApprovalHitl,
)
from swiss_ai_hub.agent.agents.namespace_selection_agent.llm.namespace_decision import NamespaceDecision
from swiss_ai_hub.agent.agents.namespace_selection_agent.namespace_selection_agent import (
    DETERMINATION_MAX_OUTPUT_TOKENS,
    NamespaceSelectionAgent,
)
from swiss_ai_hub.agent.agents.namespace_selection_agent.utils import (
    format_approval_question,
    format_available_namespaces,
    format_conversation_history,
)


class TestNamespaceDecision:
    """Tests for NamespaceDecision model."""

    def test_decision_with_enough_info(self):
        """Test creating a decision when enough info is available."""
        decision = NamespaceDecision(
            has_enough_information=True,
            selected_namespaces={"bucket1": "ns1"},
            reasoning="User clearly mentioned topic X",
        )
        assert decision.has_enough_information is True
        assert decision.selected_namespaces == {"bucket1": "ns1"}
        assert decision.follow_up_question is None

    def test_decision_needs_more_info(self):
        """Test creating a decision when more info is needed."""
        decision = NamespaceDecision(
            has_enough_information=False,
            follow_up_question="What topic are you interested in?",
            reasoning="User query is too vague",
        )
        assert decision.has_enough_information is False
        assert decision.selected_namespaces is None
        assert decision.follow_up_question == "What topic are you interested in?"

    def test_nullable_fields_are_described_as_always_provided(self):
        """Strict structured output marks every property required, so a field that may be null must
        instruct the model to emit null rather than omit the key - a model that omits it cannot
        terminate the guided-decoding grammar and burns its whole token budget on whitespace."""
        for field_name, field_info in NamespaceDecision.model_fields.items():
            if type(None) not in get_args(field_info.annotation):
                continue
            description = field_info.description or ""
            assert "null" in description.lower(), (
                f"'{field_name}' accepts null and is therefore required by the strict schema, but its "
                f"description does not tell the model to provide null: {description!r}"
            )

    def test_strict_response_format_still_requires_every_property(self):
        """The canary for the assumption above: if OpenAI stopped forcing every property into
        `required`, the prompt contract this agent maintains would no longer be necessary. Asserts
        someone else's behaviour, so a moved private symbol must skip rather than fail the build."""
        try:
            from openai.resources.chat.completions.completions import _type_to_response_format
        except ImportError:
            pytest.skip("openai._type_to_response_format moved; strict-mode canary cannot run")

        json_schema = _type_to_response_format(NamespaceDecision)["json_schema"]

        assert json_schema["strict"] is True
        assert set(json_schema["schema"]["required"]) == set(json_schema["schema"]["properties"])


class TestFormatting:
    """Tests for formatting functions."""

    def test_format_available_namespaces(self):
        """Test formatting namespaces for LLM prompt."""
        available = {"bucket1": ["ns1", "ns2"], "bucket2": ["ns3"]}
        result = format_available_namespaces(available)
        assert "bucket1" in result
        assert "ns1" in result
        assert "ns2" in result
        assert "bucket2" in result
        assert "ns3" in result

    def test_format_conversation_history(self):
        """Test formatting conversation history for LLM prompt."""
        history = [
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi there"},
        ]
        result = format_conversation_history(history)
        assert "USER: Hello" in result
        assert "ASSISTANT: Hi there" in result

    def test_format_approval_question(self):
        """Test formatting approval question with namespaces."""
        selected = {"bucket1": "ns1", "bucket2": "ns2"}
        template = LocaleString(en="Approve these?\n{namespaces}")
        t = MagicMock()
        t.extract = lambda x: x.en if hasattr(x, "en") else x
        result = format_approval_question(selected, template, t)
        assert "bucket1" in result
        assert "ns1" in result
        assert "bucket2" in result
        assert "ns2" in result


class TestEvents:
    """Tests for event definitions."""

    def test_determine_namespaces_event_creation(self):
        """Test creating a DetermineNamespacesEvent."""
        event = DetermineNamespacesEvent()
        assert event is not None

    def test_follow_up_question_hitl_invoke(self):
        """Test creating a FollowUpQuestionHitl request via invoke."""
        request = FollowUpQuestionHitl.invoke(
            question="What topic are you interested in?",
        )
        assert request.question == "What topic are you interested in?"

    def test_namespace_approval_hitl_invoke(self):
        """Test creating a NamespaceApprovalHitl request via invoke."""
        request = NamespaceApprovalHitl.invoke(
            question="Approve these namespaces?",
        )
        assert request.question == "Approve these namespaces?"


class TestConfig:
    """Tests for configuration."""

    def test_config_creation_requires_llm(self):
        """Test that config requires LLM configuration."""
        # This test verifies the config structure - actual LLMConfig creation
        # requires LiteLLM proxy settings, so we just check the field exists
        assert hasattr(NamespaceSelectionAgentConfig, "model_fields")
        assert "llm" in NamespaceSelectionAgentConfig.model_fields
        assert "bucket_names" in NamespaceSelectionAgentConfig.model_fields
        assert "rag_delegation" in NamespaceSelectionAgentConfig.model_fields


class _FakeLLM:
    """Stands in for the LLM yielded by ``cost_reporting_llm``, which is built fresh per call."""

    def __init__(self, *, result=None, error=None, max_tokens=8192):
        self.max_tokens = max_tokens
        self._result = result
        self._error = error
        self.call_count = 0

    async def astructured_predict(self, *_args, **_kwargs):
        self.call_count += 1
        if self._error is not None:
            raise self._error
        return self._result


class _FakeRunContext:
    def __init__(self, data: dict):
        self.data = data

    async def get(self, key, default=None):
        return self.data.get(key, default)

    async def set(self, key, value):
        self.data[key] = value


class _FakeLocaleHandler:
    """Returns the i18n key itself, so assertions can name the key the step is expected to use."""

    locale = "en"

    def __call__(self, key, **_kwargs):
        return key

    @staticmethod
    def extract(value):
        return value if isinstance(value, str) else "{namespaces}"


def _truncated_json_error() -> ValidationError:
    """The real error strict guided decoding produces when the model omits a property and pads whitespace."""
    try:
        NamespaceDecision.model_validate_json('{\n  "has_enough_information": true\n  \n  \n')
    except ValidationError as invalid_json:
        return invalid_json
    raise AssertionError("expected truncated JSON to fail validation")


DEFAULT_AVAILABLE = {"defaultknowledge": ["hr-policies", "it-support"], "sharedknowledge": ["product-specs"]}
_TRANSLATIONS_DIR = Path(swiss_ai_hub.agent.__file__).parent / "i18n" / "translations" / "agent"


async def _run_determination(llm: _FakeLLM, *, available=None, history=None):
    """Invoke the determination step with the collaborators the dispatcher would normally inject."""
    agent = NamespaceSelectionAgent.__new__(NamespaceSelectionAgent)
    cost_reporting_finished = []

    @asynccontextmanager
    async def cost_reporting_llm(_displayer, *, user=None):
        yield llm
        cost_reporting_finished.append(True)

    agent_config = MagicMock()
    agent_config.task_llm.cost_reporting_llm = cost_reporting_llm
    agent_config.max_conversation_history_entries = 20
    agent_config.approval_message_template = "Query these sources:\n{namespaces}\nApprove?"

    run_context = _FakeRunContext(
        {
            "available_namespaces": DEFAULT_AVAILABLE if available is None else available,
            "conversation_history": history if history is not None else [{"role": "user", "content": "leave policy?"}],
        }
    )
    displayer = AsyncMock()
    result = await NamespaceSelectionAgent.determine_namespaces_step(
        agent, DetermineNamespacesEvent(), agent_config, run_context, displayer, _FakeLocaleHandler(), fake_user()
    )
    return result, displayer, run_context, bool(cost_reporting_finished)


class TestDeterminationTokenCeiling:
    """AC2: a model that omits a property must not be able to burn the full output budget."""

    @pytest.mark.asyncio
    async def test_output_budget_is_capped_for_this_call(self):
        llm = _FakeLLM(
            result=NamespaceDecision(has_enough_information=False, follow_up_question="which?", reasoning="r")
        )
        await _run_determination(llm)
        assert llm.max_tokens == DETERMINATION_MAX_OUTPUT_TOKENS

    @pytest.mark.asyncio
    async def test_ceiling_below_the_cap_is_left_alone(self):
        """The cap is an upper bound, never a raise - a tighter configured budget stays tighter."""
        llm = _FakeLLM(
            result=NamespaceDecision(has_enough_information=False, follow_up_question="which?", reasoning="r"),
            max_tokens=256,
        )
        await _run_determination(llm)
        assert llm.max_tokens == 256


class TestDeterminationUnparseableOutput:
    """AC3: unparseable structured output must reach the user as a sentence, never as a Pydantic dump."""

    @pytest.mark.asyncio
    async def test_validation_error_stops_the_run_with_a_readable_message(self):
        result, displayer, _, _ = await _run_determination(_FakeLLM(error=_truncated_json_error()))

        assert isinstance(result, StopEvent)
        displayer.display_chunk.assert_awaited_once()
        assert (
            displayer.display_chunk.await_args.args[0]
            == "agent.namespace_selection_agent.messages.determination_failed"
        )

    @pytest.mark.asyncio
    async def test_value_error_is_handled_the_same_way(self):
        """``ResilientOpenAILike`` treats ValueError as malformed output too, so this step must agree."""
        result, displayer, _, _ = await _run_determination(_FakeLLM(error=ValueError("no content")))

        assert isinstance(result, StopEvent)
        displayer.display_chunk.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_infrastructure_errors_still_propagate(self):
        """A gateway failure is not a malformed answer - masking it as "please rephrase" would hide outages."""
        llm = _FakeLLM(error=TimeoutError("gateway timed out"))

        with pytest.raises(TimeoutError):
            await _run_determination(llm)

    @pytest.mark.asyncio
    async def test_costs_are_still_reported_when_output_is_unparseable(self):
        """Returning from inside the cost-reporting context is a normal exit, so usage must still be recorded."""
        _, _, _, cost_reported = await _run_determination(_FakeLLM(error=_truncated_json_error()))
        assert cost_reported is True


class TestDeterminationDecisionRouting:
    """The three decision outcomes must keep working; the guarded call must not change them."""

    @pytest.mark.asyncio
    async def test_clarification_decision_asks_the_model_s_question(self):
        llm = _FakeLLM(
            result=NamespaceDecision(
                has_enough_information=False,
                follow_up_question="Did you mean hr-policies or it-support?",
                reasoning="ambiguous",
            )
        )
        result, _, _, _ = await _run_determination(llm)

        assert isinstance(result, FollowUpQuestionHitl.request)
        assert result.question == "Did you mean hr-policies or it-support?"

    @pytest.mark.asyncio
    async def test_valid_selection_requests_approval_and_stores_the_proposal(self):
        """The happy path: a usable decision proposes namespaces and waits for the user to approve."""
        selected = {"defaultknowledge": "hr-policies", "sharedknowledge": "product-specs"}
        llm = _FakeLLM(
            result=NamespaceDecision(has_enough_information=True, selected_namespaces=selected, reasoning="clear")
        )
        result, _, run_context, _ = await _run_determination(llm)

        assert isinstance(result, NamespaceApprovalHitl.request)
        assert "hr-policies" in result.question
        assert run_context.data["proposed_namespaces"] == selected

    @pytest.mark.asyncio
    async def test_hallucinated_namespace_loops_back_for_another_attempt(self):
        """An invented namespace is fed back as a correction rather than proposed to the user."""
        llm = _FakeLLM(
            result=NamespaceDecision(
                has_enough_information=True,
                selected_namespaces={"defaultknowledge": "does-not-exist"},
                reasoning="hallucinated",
            )
        )
        result, _, run_context, _ = await _run_determination(llm)

        assert isinstance(result, DetermineNamespacesEvent)
        assert "proposed_namespaces" not in run_context.data
        assert run_context.data["conversation_history"][-1]["role"] == "system"


class TestDeterminationPromptContract:
    """The strict schema requires every property, so schema and prompt must both demand all of them."""

    def test_every_locale_instructs_the_model_to_send_all_fields(self):
        """A prompt edit that misses a locale would silently reintroduce the bug for those users."""
        for locale in ("en", "de", "fr", "it"):
            path = _TRANSLATIONS_DIR / f"namespace_selection_agent.{locale}.yml"
            translations = yaml.safe_load(path.read_text(encoding="utf-8"))
            prompt = translations["prompts"]["determination"]
            missing = [field for field in NamespaceDecision.model_fields if field not in prompt]
            assert not missing, f"{locale} determination prompt never names {missing}"
            assert translations["messages"]["determination_failed"], f"{locale} is missing determination_failed"


class TestAdvertisedStartEvents:
    """The RAG-delegation picker in the Admin UI lists agent classes by their advertised start events.

    `NamespaceSelectionAgent` must not advertise `RAGStartEvent`: it cannot be started by one, and
    advertising it put this agent in its own delegation picker, where selecting it made a profile
    delegate to itself and the run hung forever with nothing logged.
    """

    def test_rag_start_event_is_not_advertised(self):
        start_event_names = {event.__name__ for event in NamespaceSelectionAgent.get_start_events()}
        assert "RAGStartEvent" not in start_event_names

    def test_chat_message_is_still_the_entry_point(self):
        start_event_names = {event.__name__ for event in NamespaceSelectionAgent.get_start_events()}
        assert start_event_names == {"UserMessageEvent"}


class _FakeAccess:
    """Grants exactly the listed (database, namespace) pairs, the way the injected `AccessChecker` would."""

    def __init__(self, readable: set[tuple[str, str]]):
        self.readable = readable

    def has_access_to_knowledge_namespace(self, database, namespace):
        return (database, namespace) in self.readable

    def scope_only(self):
        """A login, or a token limited to nothing: there is no scope to narrow an unrestricted profile by."""
        return None


class _FakeThreadContext(_FakeRunContext):
    async def delete(self, key):
        self.data.pop(key, None)


@pytest.fixture
def collection_labels(monkeypatch) -> None:
    monkeypatch.setattr(
        KnowledgeCollectionLabel,
        "of_reference",
        lambda reference, _locale: f"{reference.database.title()} / {reference.namespace.title()}",
    )


SELECTION_LABELS = ["Defaultknowledge / Hr-Policies", "Sharedknowledge / Product-Specs"]
SELECTION = {"defaultknowledge": "hr-policies", "sharedknowledge": "product-specs"}


def _delegating_config(*, restrict: bool) -> MagicMock:
    agent_config = MagicMock()
    agent_config.restrict_to_user_access = restrict
    agent_config.rag_delegation.rag_agent.agent_class = "RAGAgent"
    agent_config.rag_delegation.rag_agent.agent_id = "rag-agent"
    return agent_config


def _user_message() -> MagicMock:
    return MagicMock(messages=[], user=fake_user(), locale="en", files=[])


def _forwarded_pairs(result) -> dict[str, str]:
    return {pair.bucket_name: pair.namespace_name for pair in result.start_event.selected_namespaces}


async def _approve(access, *, restrict=True):
    agent = NamespaceSelectionAgent.__new__(NamespaceSelectionAgent)
    thread_context = _FakeThreadContext({})
    displayer = AsyncMock()
    result = await NamespaceSelectionAgent.process_approval_approved_step(
        agent,
        MagicMock(),
        _user_message(),
        _delegating_config(restrict=restrict),
        _FakeRunContext({"proposed_namespaces": SELECTION}),
        thread_context,
        displayer,
        _FakeLocaleHandler(),
        access,
    )
    return result, displayer, thread_context


async def _forward(access, *, restrict=True):
    agent = NamespaceSelectionAgent.__new__(NamespaceSelectionAgent)
    thread_context = _FakeThreadContext({"namespace_selection": SELECTION})
    displayer = AsyncMock()
    result = await NamespaceSelectionAgent.forward_to_rag_step(
        agent,
        _user_message(),
        _delegating_config(restrict=restrict),
        thread_context,
        displayer,
        _FakeLocaleHandler(),
        None,
        access,
    )
    return result, displayer, thread_context


@pytest.mark.usefixtures("collection_labels")
class TestSelectionRevalidatedOnHandOver:
    """An approved selection outlives its turn, so access revoked since then must hold on every hand-over to RAG."""

    @pytest.mark.asyncio
    async def test_approval_forwards_and_stores_only_what_the_user_may_still_read(self):
        access = _FakeAccess({("defaultknowledge", "hr-policies")})

        result, _, thread_context = await _approve(access)

        assert _forwarded_pairs(result) == {"defaultknowledge": "hr-policies"}
        assert thread_context.data["namespace_selection"] == {"defaultknowledge": "hr-policies"}

    @pytest.mark.asyncio
    async def test_approval_of_nothing_readable_stops_and_stores_nothing(self):
        result, displayer, thread_context = await _approve(_FakeAccess(set()))

        assert isinstance(result, StopEvent)
        assert "namespace_selection" not in thread_context.data
        displayer.display_chunk.assert_not_awaited()
        assert displayer.display_notice.await_args.args == (
            NoticeKind.NO_ACCESSIBLE_KNOWLEDGE,
            "agent.namespace_selection_agent.messages.no_accessible_knowledge",
        )
        assert displayer.display_notice.await_args.kwargs["items"] == SELECTION_LABELS

    @pytest.mark.asyncio
    async def test_forward_drops_namespaces_revoked_since_approval(self):
        access = _FakeAccess({("sharedknowledge", "product-specs")})

        result, _, thread_context = await _forward(access)

        assert _forwarded_pairs(result) == {"sharedknowledge": "product-specs"}
        assert thread_context.data["namespace_selection"] == SELECTION

    @pytest.mark.asyncio
    async def test_forward_with_everything_revoked_stops_and_clears_the_stale_selection(self):
        result, displayer, thread_context = await _forward(_FakeAccess(set()))

        assert isinstance(result, StopEvent)
        assert "namespace_selection" not in thread_context.data
        displayer.display_chunk.assert_not_awaited()
        assert displayer.display_notice.await_args.args == (
            NoticeKind.NO_ACCESSIBLE_KNOWLEDGE,
            "agent.namespace_selection_agent.messages.no_accessible_knowledge",
        )
        assert displayer.display_notice.await_args.kwargs["items"] == SELECTION_LABELS

    @pytest.mark.asyncio
    async def test_without_the_setting_the_stored_selection_is_forwarded_unchanged(self):
        result, _, _ = await _forward(_FakeAccess(set()), restrict=False)

        assert _forwarded_pairs(result) == SELECTION

    @pytest.mark.asyncio
    async def test_a_run_without_a_user_keeps_the_stored_selection(self):
        result, _, _ = await _forward(None)

        assert _forwarded_pairs(result) == SELECTION


def _token_scoped(*scope: str) -> AccessChecker:
    """An owner who may read everything, behind an API token limited to the given rules (#2653)."""
    return AccessChecker(["aihub.user.>"], tenant_access_rules=["aihub.user.>"], scope_access_rules=list(scope))


@pytest.mark.usefixtures("collection_labels")
class TestTokenScopeOnAnUnrestrictedProfile:
    """The profile does not restrict retrieval to the user, but a token's scope caps every run it starts."""

    @pytest.mark.asyncio
    async def test_forward_hands_over_only_what_the_scope_reaches(self):
        access = _token_scoped("aihub.user.knowledge.sharedknowledge.>")

        result, _, _ = await _forward(access, restrict=False)

        assert _forwarded_pairs(result) == {"sharedknowledge": "product-specs"}

    @pytest.mark.asyncio
    async def test_approval_of_nothing_in_the_scope_stops(self):
        result, displayer, _ = await _approve(_token_scoped("aihub.user.agent.RAGAgent.rag-agent"), restrict=False)

        assert isinstance(result, StopEvent)
        assert displayer.display_notice.await_args.kwargs["items"] == SELECTION_LABELS


def _bucket(bucket_id: str, *, deleting: bool = False) -> MagicMock:
    return MagicMock(id=bucket_id, deleting=deleting)


def _namespace(namespace_name: str, *, deleting: bool = False) -> MagicMock:
    return MagicMock(namespace_name=namespace_name, deleting=deleting)


async def _run_initialization(monkeypatch, buckets: dict, namespaces: dict, access=None, *, restrict=False):
    def get_bucket(bucket_name):
        if bucket_name not in buckets:
            raise DoesNotExist
        return buckets[bucket_name]

    monkeypatch.setattr(BucketEntity, "get_bucket_by_bucket_name", get_bucket)
    monkeypatch.setattr(NamespaceEntity, "get_namespaces_by_bucket", lambda bucket_id: namespaces[bucket_id])

    agent = NamespaceSelectionAgent.__new__(NamespaceSelectionAgent)
    agent_config = MagicMock(bucket_names=list(buckets), restrict_to_user_access=restrict)
    run_context = _FakeRunContext({})
    displayer = AsyncMock()
    result = await NamespaceSelectionAgent.initialize_determination_step(
        agent,
        MagicMock(user_query="leave policy?"),
        agent_config,
        run_context,
        displayer,
        _FakeLocaleHandler(),
        access=access,
    )
    return result, displayer, run_context


async def _initialize(monkeypatch, buckets: dict, namespaces: dict, access=None) -> dict[str, list[str]]:
    _, _, run_context = await _run_initialization(monkeypatch, buckets, namespaces, access)
    return run_context.data["available_namespaces"]


class TestKnowledgePendingDeletionIsNotOfferedToModel:
    """Deleting a database only marks its rows as deleted.
    Until the teardown process removes them, the agent must ensure they are not
    exposed to the model.
    """

    @pytest.mark.asyncio
    async def test_database_being_deleted_is_skipped(self, monkeypatch):
        available = await _initialize(
            monkeypatch,
            buckets={"kept": _bucket("kept"), "removed": _bucket("removed", deleting=True)},
            namespaces={"kept": [_namespace("hr")], "removed": [_namespace("old")]},
        )

        assert available == {"kept": ["hr"]}

    @pytest.mark.asyncio
    async def test_folder_being_deleted_is_skipped(self, monkeypatch):
        available = await _initialize(
            monkeypatch,
            buckets={"kept": _bucket("kept")},
            namespaces={"kept": [_namespace("hr"), _namespace("old", deleting=True)]},
        )

        assert available == {"kept": ["hr"]}

    @pytest.mark.asyncio
    async def test_database_whose_every_folder_is_being_deleted_is_skipped(self, monkeypatch):
        available = await _initialize(
            monkeypatch,
            buckets={"kept": _bucket("kept"), "emptied": _bucket("emptied")},
            namespaces={"kept": [_namespace("hr")], "emptied": [_namespace("old", deleting=True)]},
        )

        assert available == {"kept": ["hr"]}


class TestTokenScopeOnTheOfferedNamespaces:
    @pytest.mark.asyncio
    async def test_a_token_scope_leaves_out_what_it_does_not_name(self, monkeypatch):
        available = await _initialize(
            monkeypatch,
            buckets={"kept": _bucket("kept"), "other": _bucket("other")},
            namespaces={"kept": [_namespace("hr"), _namespace("finance")], "other": [_namespace("specs")]},
            access=_token_scoped("aihub.user.knowledge.kept.hr"),
        )

        assert available == {"kept": ["hr"]}


@pytest.mark.usefixtures("collection_labels")
class TestNothingToOffer:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("restrict", "access"),
        [(True, _FakeAccess(set())), (False, _token_scoped("aihub.user.agent.RAGAgent.rag-agent"))],
    )
    async def test_every_live_namespace_is_named_when_none_is_readable(self, monkeypatch, restrict, access):
        result, displayer, run_context = await _run_initialization(
            monkeypatch,
            buckets={"first": _bucket("first"), "second": _bucket("second")},
            namespaces={
                "first": [_namespace("hr"), _namespace("finance"), _namespace("old", deleting=True)],
                "second": [_namespace("specs")],
            },
            access=access,
            restrict=restrict,
        )

        assert isinstance(result, StopEvent)
        assert "available_namespaces" not in run_context.data
        assert displayer.display_notice.await_args.args[0] == NoticeKind.NO_ACCESSIBLE_KNOWLEDGE
        assert displayer.display_notice.await_args.kwargs["items"] == [
            "First / Hr",
            "First / Finance",
            "Second / Specs",
        ]
