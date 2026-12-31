from datetime import UTC, date, datetime, timedelta

import pytest
from mongoengine import connect, disconnect
from pymongo import monitoring

from swiss_ai_hub.core.events.agent.display.thought_event import ThoughtEvent
from swiss_ai_hub.core.events.agent.record_extraction.extract_records_event import ExtractRecordsEvent
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_criteria import KnowledgeDocumentCriteria
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_selection import (
    KnowledgeDocumentSelection,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.path_date_range import PathDateRange
from swiss_ai_hub.core.generative_ai.retrievers.bucket_namespace_pair import BucketNamespacePair
from swiss_ai_hub.core.infrastructure.api.ai_hub_settings import AIHubSettings
from swiss_ai_hub.core.infrastructure.mongo.mongo_settings import MongoSettings
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.topic_managers.agents.agent_topic_manager import AgentTopicManager
from swiss_ai_hub.core.topics.agents.agent_instance_topic import AgentInstanceTopic


@pytest.fixture
def mongo_connection():
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
    )
    yield
    disconnect()


@pytest.fixture(autouse=True)
def clean_events(mongo_connection):
    PersistedAgentEventEntity.objects.delete()
    yield
    PersistedAgentEventEntity.objects.delete()


def _persist_event(
    thread_id: str,
    event_parents: list[str],
    event_id: str,
    event_type: str = AgentTopicManager.CONTROL_EVENT,
    display_id: str = "disp",
    agent_id: str = "test",
    agent_class: str = "TestAgent",
    run_id: str = "run",
    created_at: int = 1_730_000_000_000_000_000,
    data: dict | None = None,
) -> None:
    """Insert a minimal persisted event for repository query tests."""
    PersistedAgentEventEntity(
        agent_class=agent_class,
        agent_id=agent_id,
        thread_id=thread_id,
        display_id=display_id,
        run_id=run_id,
        event_id=event_id,
        event_type=event_type,
        event_name=event_parents[0],
        event_data={"created_at": created_at, **(data or {})},
        event_parents=event_parents,
    ).save()


class TestAgentsByThread:
    """A thread's own agent list misses agents a chat switched to and sub-agents; its events name them all."""

    def test_lists_every_agent_with_an_event_once_per_thread(self):
        _persist_event("t1", ["StartEvent"], "e1", agent_class="RAGAgent", agent_id="hr-bot")
        _persist_event("t1", ["StopEvent"], "e2", agent_class="RAGAgent", agent_id="hr-bot")
        _persist_event("t1", ["StartEvent"], "e3", agent_class="EmailAgent", agent_id="mail")
        _persist_event("t2", ["StartEvent"], "e4", agent_class="RAGAgent", agent_id="finance")
        _persist_event("t3", ["StartEvent"], "e5", agent_class="RAGAgent", agent_id="other")

        agents_by_thread = PersistedAgentEventEntity.agents_by_thread(["t1", "t2", "t-without-events"])

        assert sorted(agents_by_thread["t1"]) == [("EmailAgent", "mail"), ("RAGAgent", "hr-bot")]
        assert agents_by_thread["t2"] == [("RAGAgent", "finance")]
        assert set(agents_by_thread) == {"t1", "t2"}

    def test_leaves_out_the_members_own_messages(self):
        """A member's message is published as the UserAgent, which no token scope could name."""
        _persist_event("t1", ["UserMessageEvent"], "e1", agent_class="UserAgent", agent_id="member-1")
        _persist_event("t1", ["StartEvent"], "e2", agent_class="RAGAgent", agent_id="hr-bot")
        _persist_event("t2", ["UserMessageEvent"], "e3", agent_class="UserAgent", agent_id="member-1")

        assert PersistedAgentEventEntity.agents_by_thread(["t1", "t2"]) == {"t1": [("RAGAgent", "hr-bot")]}


class TestThreadIdsByStatus:
    def test_exception_event_makes_thread_failed(self):
        _persist_event("t_fail", ["ExceptionEvent"], "e1")
        assert PersistedAgentEventEntity.thread_ids_by_status("failed") == ["t_fail"]
        assert PersistedAgentEventEntity.thread_ids_by_status("active") == []
        assert PersistedAgentEventEntity.thread_ids_by_status("completed") == []

    def test_unbalanced_start_is_active(self):
        _persist_event("t_active", ["StartEvent"], "e1")
        assert PersistedAgentEventEntity.thread_ids_by_status("active") == ["t_active"]
        assert PersistedAgentEventEntity.thread_ids_by_status("completed") == []

    def test_balanced_start_stop_is_completed(self):
        _persist_event("t_done", ["StartEvent"], "e1")
        _persist_event("t_done", ["StopEvent"], "e2")
        assert PersistedAgentEventEntity.thread_ids_by_status("completed") == ["t_done"]
        assert PersistedAgentEventEntity.thread_ids_by_status("active") == []

    def test_failed_takes_precedence_over_active(self):
        _persist_event("t1", ["StartEvent"], "e1")
        _persist_event("t1", ["ExceptionEvent"], "e2")
        assert PersistedAgentEventEntity.thread_ids_by_status("failed") == ["t1"]
        assert PersistedAgentEventEntity.thread_ids_by_status("active") == []

    def test_duplicate_event_id_is_not_double_counted(self):
        _persist_event("t_dup", ["StartEvent"], "e1")
        _persist_event("t_dup", ["StopEvent"], "e2")
        _persist_event("t_dup", ["StartEvent"], "e1")
        assert PersistedAgentEventEntity.thread_ids_by_status("completed") == ["t_dup"]
        assert PersistedAgentEventEntity.thread_ids_by_status("active") == []

    def test_start_event_must_be_control_type(self):
        _persist_event("t_disp", ["StartEvent"], "e1", event_type=AgentTopicManager.DISPLAY_EVENT)
        assert PersistedAgentEventEntity.thread_ids_by_status("active") == []
        assert PersistedAgentEventEntity.thread_ids_by_status("completed") == ["t_disp"]

    def test_thread_with_no_events_is_in_no_bucket(self):
        assert PersistedAgentEventEntity.thread_ids_by_status("active") == []
        assert PersistedAgentEventEntity.thread_ids_by_status("completed") == []
        assert PersistedAgentEventEntity.thread_ids_by_status("failed") == []

    def test_thread_ids_param_scopes_the_aggregation(self):
        _persist_event("t_a", ["StartEvent"], "e1")
        _persist_event("t_b", ["StartEvent"], "e2")
        assert PersistedAgentEventEntity.thread_ids_by_status("active", thread_ids=["t_a"]) == ["t_a"]

    def test_multiple_threads_same_status_returned_unordered(self):
        _persist_event("t_x", ["ExceptionEvent"], "e1")
        _persist_event("t_y", ["ExceptionEvent"], "e2")
        # the pipeline has no $sort, so compare as a set
        assert set(PersistedAgentEventEntity.thread_ids_by_status("failed")) == {"t_x", "t_y"}


class TestThreadIdForDisplay:
    def test_resolves_thread_from_display(self):
        _persist_event("t_owner", ["StartEvent"], "e1", display_id="d1")
        assert PersistedAgentEventEntity.thread_id_for_display("d1") == "t_owner"

    def test_returns_none_for_unknown_display(self):
        assert PersistedAgentEventEntity.thread_id_for_display("missing") is None

    def test_aitl_delegation_shares_one_thread_for_a_display(self):
        # NamespaceSelectionAgent -> RAGAgent: same thread_id + display_id, different agent/run.
        _persist_event("t_shared", ["StartEvent"], "e1", display_id="d1", agent_id="namespace", run_id="r1")
        _persist_event("t_shared", ["StartEvent"], "e2", display_id="d1", agent_id="rag", run_id="r2")
        assert PersistedAgentEventEntity.thread_id_for_display("d1") == "t_shared"

    def test_distinct_displays_resolve_to_their_own_threads(self):
        # Side-by-side: each column is a separate message -> distinct display_id -> distinct thread.
        _persist_event("t_a", ["StartEvent"], "e1", display_id="d_a")
        _persist_event("t_b", ["StartEvent"], "e2", display_id="d_b")
        assert PersistedAgentEventEntity.thread_id_for_display("d_a") == "t_a"
        assert PersistedAgentEventEntity.thread_id_for_display("d_b") == "t_b"


class TestConversationEventsForThread:
    def test_user_agent_markers_select_user_and_hitl_displays(self):
        _persist_event(
            "thread",
            ["UserMessageEvent"],
            "visible-user",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            display_id="user-display",
            agent_class="UserAgent",
        )
        _persist_event(
            "thread",
            ["HumanInTheLoopResponseEvent"],
            "visible-hitl",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            display_id="hitl-display",
            agent_class="UserAgent",
        )
        _persist_event(
            "thread",
            ["UserMessageEvent"],
            "wrong-agent",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            display_id="hidden-agent-display",
        )
        _persist_event(
            "thread",
            ["UserMessageEvent"],
            "wrong-type",
            event_type=AgentTopicManager.CONTROL_EVENT,
            display_id="hidden-control-display",
            agent_class="UserAgent",
        )
        _persist_event(
            "thread",
            ["NotUserMessageEvent"],
            "substring-only-parent",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            display_id="hidden-substring-display",
            agent_class="UserAgent",
        )

        events = PersistedAgentEventEntity.conversation_events_for_thread("thread")

        assert {event.event_id for event in events} == {"visible-user", "visible-hitl"}

    def test_returns_only_projectable_events_on_visible_displays(self):
        _persist_event(
            "thread",
            ["UserMessageEvent"],
            "user",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            display_id="visible",
            agent_class="UserAgent",
            created_at=1,
        )
        _persist_event(
            "thread",
            ["ChunkEvent"],
            "chunk",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            display_id="visible",
            created_at=2,
        )
        _persist_event(
            "thread",
            ["HumanInTheLoopRequestEvent"],
            "hitl-request",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            display_id="visible",
            created_at=3,
        )
        _persist_event(
            "thread",
            ["StopEvent"],
            "stop",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            display_id="visible",
            created_at=4,
        )
        _persist_event(
            "thread",
            ["ThoughtEvent"],
            "irrelevant-visible",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            display_id="visible",
            created_at=5,
        )
        _persist_event(
            "thread",
            ["RetrievalAgentInTheLoopResponseEvent", "AgentInTheLoopResponseEvent"],
            "malformed-hidden",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            display_id="hidden",
            created_at=6,
        )
        _persist_event(
            "other-thread",
            ["UserMessageEvent"],
            "other-user",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            display_id="visible",
            agent_class="UserAgent",
            created_at=7,
        )

        events = PersistedAgentEventEntity.conversation_events_for_thread("thread")

        assert [event.event_id for event in events] == ["user", "chunk", "hitl-request", "stop"]

    def test_markerless_thread_returns_empty_and_warns(self, caplog):
        _persist_event(
            "thread",
            ["ChunkEvent"],
            "hidden-chunk",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            display_id="hidden",
        )

        with caplog.at_level("WARNING"):
            events = PersistedAgentEventEntity.conversation_events_for_thread("thread")

        assert events == []
        assert caplog.records[-1].message == "No client-visible display marker found for thread history"
        assert caplog.records[-1].thread_id == "thread"


def _persist_cost_event(
    event_id: str,
    user_id: str | None = None,
    tenant_id: str | None = None,
    prompt: float = 0.0,
    completion: float = 0.0,
    embedding: float | None = None,
    created_at: int | None = None,
) -> None:
    """Insert one LLMCostEvent. `embedding=None` omits the field entirely, as chat-only events do.

    Defaults to now rather than a fixed timestamp: the aggregation applies a default time window, so a
    hard-coded date would silently age out of it and turn every unfiltered assertion into an empty result.
    """
    created_at = created_at if created_at is not None else int(datetime.now(UTC).timestamp() * 1e9)
    event_data = {
        "created_at": created_at,
        "user_id": user_id,
        "tenant_id": tenant_id,
        "prompt_tokens_costs": prompt,
        "completion_tokens_costs": completion,
    }
    if embedding is not None:
        event_data["embedding_tokens_costs"] = embedding

    PersistedAgentEventEntity(
        agent_class="TestAgent",
        agent_id="test",
        thread_id="t_spend",
        display_id="disp",
        run_id="run",
        event_id=event_id,
        event_type=AgentTopicManager.DISPLAY_EVENT,
        event_name="LLMCostEvent",
        event_data=event_data,
        event_parents=["LLMCostEvent", "CostEvent", "DisplayEvent"],
    ).save()


class TestLLMSpendAggregation:
    def test_groups_and_sums_per_user(self):
        _persist_cost_event("e1", user_id="u1", tenant_id="acme", prompt=1.0, completion=2.0)
        _persist_cost_event("e2", user_id="u1", tenant_id="acme", prompt=0.5, completion=0.25)
        _persist_cost_event("e3", user_id="u2", tenant_id="acme", prompt=4.0)

        spend = {row.user_id: row for row in PersistedAgentEventEntity.get_llm_spend_by_user()}

        assert spend["u1"].calls == 2
        assert spend["u1"].total_costs == pytest.approx(3.75)
        assert spend["u1"].prompt_tokens_costs == pytest.approx(1.5)
        assert spend["u2"].calls == 1
        assert spend["u2"].total_costs == pytest.approx(4.0)

    def test_groups_per_tenant_across_users(self):
        _persist_cost_event("e1", user_id="u1", tenant_id="acme", prompt=1.0)
        _persist_cost_event("e2", user_id="u2", tenant_id="acme", prompt=2.0)
        _persist_cost_event("e3", user_id="u3", tenant_id="globex", prompt=5.0)

        spend = {row.tenant_id: row for row in PersistedAgentEventEntity.get_llm_spend_by_tenant()}

        assert spend["acme"].calls == 2
        assert spend["acme"].total_costs == pytest.approx(3.0)
        assert spend["globex"].total_costs == pytest.approx(5.0)

    def test_duplicate_event_id_counted_once(self):
        """~16% of real cost events are persisted twice; counting both would inflate every bill."""
        _persist_cost_event("dup", user_id="u1", tenant_id="acme", prompt=2.0)
        _persist_cost_event("dup", user_id="u1", tenant_id="acme", prompt=2.0)

        spend = PersistedAgentEventEntity.get_llm_spend_by_user()

        assert len(spend) == 1
        assert spend[0].calls == 1
        assert spend[0].total_costs == pytest.approx(2.0)

    def test_absent_embedding_cost_does_not_poison_the_sum(self):
        """`$add` over a missing field yields null, which would zero out the whole row without `$ifNull`."""
        _persist_cost_event("e1", user_id="u1", tenant_id="acme", prompt=1.0, completion=2.0, embedding=None)

        spend = PersistedAgentEventEntity.get_llm_spend_by_user()

        assert spend[0].total_costs == pytest.approx(3.0)
        assert spend[0].embedding_tokens_costs == 0.0

    def test_tenant_filter_excludes_other_tenants(self):
        """The endpoint relies on this to keep one tenant's admin from seeing another tenant's users."""
        _persist_cost_event("e1", user_id="u1", tenant_id="acme", prompt=1.0)
        _persist_cost_event("e2", user_id="u2", tenant_id="globex", prompt=9.0)

        spend = PersistedAgentEventEntity.get_llm_spend_by_user(tenant_id="acme")

        assert [row.user_id for row in spend] == ["u1"]
        assert spend[0].total_costs == pytest.approx(1.0)
        # The rows are tenant-scoped, so they must say so — a null tenant would read as "no tenant".
        assert spend[0].tenant_id == "acme"

    def test_since_excludes_older_events(self):

        cutoff = datetime(2025, 1, 1, tzinfo=UTC)
        older = int(datetime(2024, 6, 1, tzinfo=UTC).timestamp() * 1e9)
        newer = int(datetime(2025, 6, 1, tzinfo=UTC).timestamp() * 1e9)
        _persist_cost_event("old", user_id="u1", tenant_id="acme", prompt=8.0, created_at=older)
        _persist_cost_event("new", user_id="u1", tenant_id="acme", prompt=1.0, created_at=newer)

        spend = PersistedAgentEventEntity.get_llm_spend_by_user(since=cutoff)

        assert spend[0].calls == 1
        assert spend[0].total_costs == pytest.approx(1.0)

    def test_naive_since_is_read_as_utc(self):
        """FastAPI hands us a naive datetime for `?since=...`; reading it as server-local time would
        shift the cutoff by the host's UTC offset and silently include or exclude hours of spend."""

        just_after = int(datetime(2025, 1, 1, 1, 0, tzinfo=UTC).timestamp() * 1e9)
        _persist_cost_event("e1", user_id="u1", tenant_id="acme", prompt=1.0, created_at=just_after)

        naive_cutoff = datetime(2025, 1, 1, 0, 0)
        aware_cutoff = datetime(2025, 1, 1, 0, 0, tzinfo=UTC)

        assert PersistedAgentEventEntity.get_llm_spend_by_user(since=naive_cutoff) == (
            PersistedAgentEventEntity.get_llm_spend_by_user(since=aware_cutoff)
        )

    def test_unfiltered_rows_carry_the_tenant(self):
        """The cross-tenant view is the one place per-tenant spend is readable — LiteLLM cannot carry
        tenant at all — so a row without it leaves an operator unable to tell whose spend it is."""
        _persist_cost_event("e1", user_id="u1", tenant_id="acme", prompt=1.0)
        _persist_cost_event("e2", user_id="u2", tenant_id="globex", prompt=2.0)

        spend = {row.user_id: row for row in PersistedAgentEventEntity.get_llm_spend_by_user()}

        assert spend["u1"].tenant_id == "acme"
        assert spend["u2"].tenant_id == "globex"

    def test_a_user_acting_in_two_tenants_is_split_per_tenant(self):
        """Spend belongs to the tenant it was incurred in; collapsing both into one row would bill a
        tenant for usage that happened elsewhere."""
        _persist_cost_event("e1", user_id="u1", tenant_id="acme", prompt=1.0)
        _persist_cost_event("e2", user_id="u1", tenant_id="globex", prompt=2.0)

        rows = sorted(PersistedAgentEventEntity.get_llm_spend_by_user(), key=lambda row: row.tenant_id)

        assert [(row.user_id, row.tenant_id) for row in rows] == [("u1", "acme"), ("u1", "globex")]
        assert rows[0].total_costs == pytest.approx(1.0)
        assert rows[1].total_costs == pytest.approx(2.0)

    def test_default_window_bounds_an_unfiltered_request(self):
        """Without a cutoff the match narrows to `event_parents` alone and the dedup stage builds one
        group per cost event ever persisted, which trips Mongo's 100MB `$group` limit in production."""
        window = PersistedAgentEventEntity.SPEND_WINDOW_DAYS
        outside = int((datetime.now(UTC) - timedelta(days=window + 1)).timestamp() * 1e9)
        inside = int((datetime.now(UTC) - timedelta(days=1)).timestamp() * 1e9)
        _persist_cost_event("old", user_id="u1", tenant_id="acme", prompt=8.0, created_at=outside)
        _persist_cost_event("new", user_id="u1", tenant_id="acme", prompt=1.0, created_at=inside)

        spend = PersistedAgentEventEntity.get_llm_spend_by_user()

        assert spend[0].calls == 1
        assert spend[0].total_costs == pytest.approx(1.0)

    def test_explicit_since_overrides_the_default_window(self):
        """An operator asking for a year of history must get it, not the default window."""
        window = PersistedAgentEventEntity.SPEND_WINDOW_DAYS
        outside = int((datetime.now(UTC) - timedelta(days=window + 1)).timestamp() * 1e9)
        _persist_cost_event("old", user_id="u1", tenant_id="acme", prompt=8.0, created_at=outside)

        spend = PersistedAgentEventEntity.get_llm_spend_by_user(since=datetime.now(UTC) - timedelta(days=window + 30))

        assert spend[0].total_costs == pytest.approx(8.0)

    def test_non_cost_events_are_ignored(self):
        _persist_event("t_spend", ["StartEvent"], "s1")
        _persist_cost_event("e1", user_id="u1", tenant_id="acme", prompt=1.0)

        spend = PersistedAgentEventEntity.get_llm_spend_by_user()

        assert len(spend) == 1
        assert spend[0].calls == 1

    def test_payload_beyond_the_attributed_fields_does_not_change_the_sum(self):
        """The pipeline projects the five fields it groups on instead of carrying `event_data` whole, so
        anything outside those fields must be unable to change the result."""
        _persist_cost_event("e1", user_id="u1", tenant_id="acme", prompt=1.0, completion=2.0)
        event = PersistedAgentEventEntity.objects(event_id="e1").first()
        event.event_data["messages"] = ["x" * 4096]
        event.event_data["model_parameters"] = {"temperature": 0.7, "prompt": "y" * 4096}
        event.save()

        spend = PersistedAgentEventEntity.get_llm_spend_by_user()

        assert spend[0].calls == 1
        assert spend[0].total_costs == pytest.approx(3.0)


_REQUEST = ["ExtractionRequestFormRequestEvent", "HumanInTheLoopRequestEvent"]
_RESPONSE = ["ExtractionRequestFormResponseEvent", "HumanInTheLoopResponseEvent"]


def _persist_request(thread_id: str, event_id: str, created_at: int) -> None:
    """A request as the platform persists it: once as a control and once as a display event."""
    for event_type in (AgentTopicManager.CONTROL_EVENT, AgentTopicManager.DISPLAY_EVENT):
        _persist_event(thread_id, _REQUEST, event_id, event_type, created_at=created_at, data={"event_id": event_id})


def _persist_response(thread_id: str, event_id: str, request_id: str, created_at: int) -> None:
    _persist_event(
        thread_id,
        _RESPONSE,
        event_id,
        created_at=created_at,
        data={"event_id": event_id, "request_event": {"event_id": request_id}},
    )


class TestOpenHumanInTheLoopRequests:
    def test_a_request_is_listed_once_although_persisted_as_control_and_display(self):
        _persist_request("t_hitl", "req1", 1)
        requests = PersistedAgentEventEntity.human_in_the_loop_request_events_for_thread("t_hitl")
        assert [request.event_id for request in requests] == ["req1"]

    def test_an_answered_request_is_not_open(self):
        _persist_request("t_hitl", "req1", 1)
        _persist_response("t_hitl", "res1", "req1", 2)
        assert PersistedAgentEventEntity.open_human_in_the_loop_requests_for_thread("t_hitl") == []

    def test_only_the_request_no_response_names_is_open(self):
        _persist_request("t_hitl", "req1", 1)
        _persist_response("t_hitl", "res1", "req1", 2)
        _persist_request("t_hitl", "req2", 3)
        _persist_request("t_hitl", "req3", 4)
        _persist_response("t_hitl", "res3", "req3", 5)
        open_requests = PersistedAgentEventEntity.open_human_in_the_loop_requests_for_thread("t_hitl")
        assert [request.event_id for request in open_requests] == ["req2"]

    def test_requests_of_other_threads_are_not_open_here(self):
        _persist_request("t_other", "req1", 1)
        assert PersistedAgentEventEntity.open_human_in_the_loop_requests_for_thread("t_hitl") == []

    def test_a_timed_out_request_is_not_open(self):
        """Still open, it would take the next chat message as its answer, which the run drops."""
        _persist_request("t_hitl", "req1", 1)
        _persist_timeout("t_hitl", "tmo1", "req1", 2)
        assert PersistedAgentEventEntity.open_human_in_the_loop_requests_for_thread("t_hitl") == []

    def test_only_the_request_the_timeout_names_is_settled(self):
        _persist_request("t_hitl", "req1", 1)
        _persist_request("t_hitl", "req2", 2)
        _persist_timeout("t_hitl", "tmo1", "req1", 3)
        open_requests = PersistedAgentEventEntity.open_human_in_the_loop_requests_for_thread("t_hitl")
        assert [request.event_id for request in open_requests] == ["req2"]

    def test_a_timeout_of_another_thread_settles_nothing_here(self):
        _persist_request("t_hitl", "req1", 1)
        _persist_timeout("t_other", "tmo1", "req1", 2)
        open_requests = PersistedAgentEventEntity.open_human_in_the_loop_requests_for_thread("t_hitl")
        assert [request.event_id for request in open_requests] == ["req1"]


_TIMEOUT = [
    "HumanInTheLoopTimeoutEvent",
    "InTheLoopTimeoutEvent",
    "ControlAndDisplayEvent",
    "DisplayEvent",
    "ControlEvent",
]


def _persist_timeout(thread_id: str, event_id: str, request_id: str, created_at: int) -> None:
    """A fired timeout as the platform persists it: only as a display event, since it is a scheduled message."""
    _persist_event(
        thread_id,
        _TIMEOUT,
        event_id,
        AgentTopicManager.DISPLAY_EVENT,
        created_at=created_at,
        data={"event_id": event_id, "request_event_id": request_id},
    )


class TestUserIdOfRun:
    def test_the_user_who_started_the_run(self):
        _persist_event("t_run", ["UserMessageEvent", "StartEvent"], "e1", run_id="r1", data={"user": {"id": "u_a"}})
        _persist_event("t_run", ["StartEvent"], "e2", run_id="r2", data={"user": {"id": "u_b"}})
        assert PersistedAgentEventEntity.user_id_of_run("r1") == "u_a"

    def test_none_without_a_persisted_start(self):
        _persist_event("t_run", ["ToolApprovalRequestEvent"], "e1", run_id="r1", data={"user": {"id": "u_a"}})
        assert PersistedAgentEventEntity.user_id_of_run("r1") is None

    def test_none_for_a_start_without_a_user(self):
        _persist_event("t_run", ["CronStartEvent", "StartEvent"], "e1", run_id="r1", data={"user": None})
        assert PersistedAgentEventEntity.user_id_of_run("r1") is None


class TestEventWithAPeriod:
    def test_an_extraction_with_a_period_is_stored_and_reads_back(self):
        period = PathDateRange(start=date(2025, 2, 1), end=date(2025, 2, 28))
        event = ExtractRecordsEvent(
            selection=KnowledgeDocumentSelection(
                any_of=[KnowledgeDocumentCriteria(path_glob="statements/**")], path_date_range=period
            ),
            fields="date, amount",
            collections=[BucketNamespacePair(bucket_name="kb", namespace_name="ns")],
        )
        topic = AgentInstanceTopic(
            agent_class="TestAgent",
            agent_id="test",
            thread_id="t_period",
            display_id="disp",
            run_id="run",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            event_name="ExtractRecordsEvent",
            event_id=event.event_id,
        )

        PersistedAgentEventEntity.persist_event(event, topic)

        stored = PersistedAgentEventEntity.objects.get(event_id=event.event_id).event_data
        assert stored["selection"]["path_date_range"] == {"start": "2025-02-01", "end": "2025-02-28"}
        assert ExtractRecordsEvent.model_validate(stored).selection.path_date_range == period


class _CommandNames(monitoring.CommandListener):
    def __init__(self) -> None:
        self.names: list[str] = []

    def started(self, event: monitoring.CommandStartedEvent) -> None:
        self.names.append(event.command_name)

    def succeeded(self, event: monitoring.CommandSucceededEvent) -> None:
        pass

    def failed(self, event: monitoring.CommandFailedEvent) -> None:
        pass


class TestStoringCost:
    def test_storing_an_event_is_one_insert_and_creates_no_indexes_again(self, mongo_connection):
        """The API stores every event of every agent; ten index commands per event once made it miss its deadlines."""
        disconnect()
        commands = _CommandNames()
        connect(
            db=AIHubSettings().MONGO_MAIN_DB_NAME,
            host=MongoSettings().CONNECTION_STRING.get_secret_value(),
            event_listeners=[commands],
        )
        event = ThoughtEvent(reasoning_content="thinking")
        topic = AgentInstanceTopic(
            agent_class="TestAgent",
            agent_id="test",
            thread_id="t_cost",
            display_id="disp",
            run_id="run",
            event_type=AgentTopicManager.DISPLAY_EVENT,
            event_name="ThoughtEvent",
            event_id=event.event_id,
        )
        PersistedAgentEventEntity.persist_event(event, topic)
        commands.names.clear()

        PersistedAgentEventEntity.persist_event(event, topic)

        assert commands.names == ["insert"]
        assert PersistedAgentEventEntity.objects(thread_id="t_cost").count() == 2
