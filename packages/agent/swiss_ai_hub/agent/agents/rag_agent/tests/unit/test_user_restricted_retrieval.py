"""With "Restrict to the user's access" on, a RAG run retrieves only from the collections the asking user may read,
and says so when that leaves nothing to search instead of answering as if the documents had no answer. Collections left
out are named when the readable ones do not answer the question, not on every question. The asking
user's rules arrive as the injected `AccessChecker`, absent on a run without a user. A run started with a scoped API
token is narrowed to the scope whatever the setting (#2653)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.events.agent import (
    CompleteConversationEvent,
    ContextInsufficientRejectEvent,
    ContextSufficientAcceptEvent,
    KnowledgeReference,
    NoticeKind,
    NoticeSeverity,
    RAGFailureReason,
    RAGFailureStopEvent,
)
from swiss_ai_hub.core.generative_ai import (
    EmbeddingModelConfig,
    KnowledgeRetrieverConfig,
    RetrievalRuntimeConfig,
    UserScopedRetrievers,
)
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler
from swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_vector_store_config import MilvusVectorStoreConfig

from swiss_ai_hub.agent.agents.expert_rag_agent.configs.expert_rag_agent_config import ExpertRAGAgentConfig
from swiss_ai_hub.agent.agents.rag_agent.configs.rag_agent_config import RAGAgentConfig
from swiss_ai_hub.agent.agents.rag_agent.events.context_insufficient_with_query_event import (
    ContextInsufficientWithQueryEvent,
)
from swiss_ai_hub.agent.agents.rag_agent.rag_agent import RAGAgent
from swiss_ai_hub.agent.agents.tests.test_task_llm_resolution import _rag_config
from swiss_ai_hub.agent.steps.guards.context_sufficient_guard_step.context_sufficient_guard_step_config import (
    ContextSufficientGuardStepConfig,
)

RAG_MODULE = "swiss_ai_hub.agent.agents.rag_agent.rag_agent"
NOTICE_MODULE = "swiss_ai_hub.agent.rag.inaccessible_knowledge"
HR = KnowledgeRetrieverConfig(
    embed_model=EmbeddingModelConfig(model_name="embedding/test"),
    vector_store=MilvusVectorStoreConfig(collection_name="hr", dimensions=1024, index_namespaces=["policies"]),
    retrieve_k=5,
)


OWNER = AccessChecker(["aihub.user.>"], tenant_access_rules=["aihub.user.>"])
SCOPE = ["aihub.user.service.agent", "aihub.user.knowledge.hr.policies"]
SCOPED = AccessChecker(["aihub.user.>"], tenant_access_rules=["aihub.user.>"], scope_access_rules=SCOPE)


def _config(guarded: bool = False, **overrides) -> RAGAgentConfig:
    guard = ContextSufficientGuardStepConfig(check_context_sufficiency=guarded)
    return _rag_config(**overrides).model_copy(update={"retrievers": [HR], "context_sufficient_guard": guard})


def _run_context() -> MagicMock:
    stored: dict = {}

    async def set_if_absent(key: str, value: object) -> bool:
        absent = key not in stored
        stored.setdefault(key, value)
        return absent

    return MagicMock(
        set=AsyncMock(side_effect=stored.__setitem__),
        get=AsyncMock(side_effect=lambda key, default=None: stored.get(key, default)),
        set_if_absent=AsyncMock(side_effect=set_if_absent),
    )


async def _retrieve(
    config: RAGAgentConfig,
    access,
    restricted: list,
    refused: list | None = None,
    displayer: MagicMock | None = None,
    run_context: MagicMock | None = None,
) -> tuple:
    displayer = displayer or MagicMock(display_chunk=AsyncMock(), display_notice=AsyncMock())
    with (
        patch(
            f"{RAG_MODULE}.UserScopedRetrievers.split_by_access",
            new=AsyncMock(return_value=(restricted, refused or [])),
        ) as scope,
        patch(
            f"{NOTICE_MODULE}.KnowledgeCollectionLabel.of_reference",
            side_effect=lambda reference, _locale: f"HR / {reference.namespace.title()}",
        ),
        patch(f"{RAG_MODULE}.do_retrieve", new=AsyncMock(return_value="retrieved")) as retrieve,
    ):
        result = await RAGAgent().retrieve_step(
            event=MagicMock(),
            _=MagicMock(),
            start_event=MagicMock(spec=[]),
            agent_config=config,
            displayer=displayer,
            t=LocaleHandler("en"),
            run_context=run_context or _run_context(),
            user=None,
            access=access,
        )
    return result, scope, retrieve


async def _judge(verdict, config: RAGAgentConfig, displayer: MagicMock, run_context: MagicMock):
    with patch(f"{RAG_MODULE}.do_context_sufficient_guard", new=AsyncMock(return_value=verdict)):
        return await RAGAgent().context_sufficient_guard_step(
            agent_config=config,
            guard_config=config.context_sufficient_guard,
            displayer=displayer,
            t=LocaleHandler("en"),
            event=MagicMock(),
            ctx=MagicMock(),
            memories=MagicMock(blocks=[]),
            files=MagicMock(),
            knowledge=MagicMock(),
            pages=MagicMock(),
            run_context=run_context,
        )


@pytest.mark.asyncio
async def test_the_setting_narrows_retrieval_to_what_the_user_may_read():
    narrowed = [MagicMock()]

    result, scope, retrieve = await _retrieve(_config(restrict_to_user_access=True), MagicMock(), narrowed)

    scope.assert_awaited_once()
    assert retrieve.await_args.args[1] is narrowed
    assert result == "retrieved"


@pytest.mark.asyncio
async def test_without_the_setting_retrieval_is_unchanged():
    _, scope, retrieve = await _retrieve(_config(), OWNER, [])

    scope.assert_not_awaited()
    assert [c.config for c in retrieve.await_args.args[1]] == [HR]


@pytest.mark.asyncio
async def test_without_the_setting_a_token_scope_still_narrows_retrieval():
    narrowed = [MagicMock()]

    _, scope, retrieve = await _retrieve(_config(), SCOPED, narrowed)

    narrowing = scope.await_args.args[1]
    assert narrowing.user_valid_access_rules == set(SCOPE)
    assert narrowing.tenant_valid_access_rules == set(SCOPE)
    assert retrieve.await_args.args[1] is narrowed


@pytest.mark.asyncio
async def test_with_the_setting_the_user_and_the_token_scope_narrow_together():
    _, scope, _ = await _retrieve(_config(restrict_to_user_access=True), SCOPED, [MagicMock()])

    assert scope.await_args.args[1] is SCOPED


@pytest.mark.asyncio
async def test_a_token_scope_reaching_none_of_it_is_told_so():
    result, _, retrieve = await _retrieve(_config(), SCOPED, [])

    retrieve.assert_not_awaited()
    assert result.stop.reason == RAGFailureReason.NO_ACCESSIBLE_KNOWLEDGE


@pytest.mark.asyncio
async def test_a_run_without_a_user_keeps_the_profile_scope():
    _, scope, retrieve = await _retrieve(_config(restrict_to_user_access=True), None, [])

    scope.assert_not_awaited()
    retrieve.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_user_who_may_read_none_of_it_is_told_so():
    result, _, retrieve = await _retrieve(_config(restrict_to_user_access=True), MagicMock(), [])

    retrieve.assert_not_awaited()
    assert isinstance(result, CompleteConversationEvent)
    assert isinstance(result.stop, RAGFailureStopEvent)
    assert result.stop.reason == RAGFailureReason.NO_ACCESSIBLE_KNOWLEDGE
    assert "not available to you" in result.stop.answer


@pytest.mark.asyncio
async def test_why_nothing_was_searched_is_a_notice_not_answer_text():
    displayer = MagicMock(display_chunk=AsyncMock(), display_notice=AsyncMock())

    await _retrieve(_config(restrict_to_user_access=True), MagicMock(), [], displayer=displayer)

    displayer.display_chunk.assert_not_awaited()
    kind, message = displayer.display_notice.await_args.args
    assert kind == NoticeKind.NO_ACCESSIBLE_KNOWLEDGE
    assert "not available to you" in message
    assert displayer.display_notice.await_args.kwargs["severity"] == NoticeSeverity.WARNING
    assert "administrator" in displayer.display_notice.await_args.kwargs["hint"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("restrict", "access"), [(True, OWNER), (False, SCOPED)])
async def test_the_collections_are_named_when_none_is_readable(restrict: bool, access: AccessChecker):
    displayer = MagicMock(display_chunk=AsyncMock(), display_notice=AsyncMock())
    refused = [
        KnowledgeReference(database="hr", namespace="salaries"),
        KnowledgeReference(database="hr", namespace="contracts"),
    ]

    result, _, _ = await _retrieve(
        _config(restrict_to_user_access=restrict), access, [], refused=refused, displayer=displayer
    )

    displayer.display_chunk.assert_not_awaited()
    assert displayer.display_notice.await_args.args[0] == NoticeKind.NO_ACCESSIBLE_KNOWLEDGE
    assert displayer.display_notice.await_args.kwargs["items"] == ["HR / Salaries", "HR / Contracts"]
    for kept in (result.stop.answer, result.answer.output_messages[0].content):
        assert "HR / Salaries" in str(kept)
        assert "HR / Contracts" in str(kept)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("live_namespaces", "named"), [(["policies", "salaries"], ["HR / Policies", "HR / Salaries"]), ([], [])]
)
async def test_an_unreadable_whole_database_is_named_by_its_live_collections(
    live_namespaces: list[str], named: list[str]
):
    displayer = MagicMock(display_chunk=AsyncMock(), display_notice=AsyncMock())
    whole = HR.model_copy(
        update={"vector_store": HR.vector_store.model_copy(update={"all_namespaces": True, "index_namespaces": []})}
    )
    outsider = AccessChecker(["aihub.user.knowledge.finance.>"], tenant_access_rules=["aihub.user.>"])
    configs = [RetrievalRuntimeConfig.from_config(whole)]
    restricted, refused = UserScopedRetrievers.split(configs, outsider, lambda _database: live_namespaces)

    result, _, retrieve = await _retrieve(
        _config(restrict_to_user_access=True), outsider, restricted, refused=refused, displayer=displayer
    )

    retrieve.assert_not_awaited()
    assert result.stop.reason == RAGFailureReason.NO_ACCESSIBLE_KNOWLEDGE
    assert displayer.display_notice.await_args.kwargs["items"] == named
    reason, *listed, hint = result.stop.answer.split("\n")
    assert "not available to you" in reason
    assert listed == [f"- {label}" for label in named]
    assert "administrator" in hint


@pytest.mark.asyncio
async def test_without_the_sufficiency_guard_collections_left_out_are_named_ahead_of_every_answer():
    displayer = MagicMock(display_chunk=AsyncMock(), display_notice=AsyncMock())
    refused = [KnowledgeReference(database="hr", namespace="salaries")]

    result, _, retrieve = await _retrieve(
        _config(restrict_to_user_access=True), MagicMock(), [MagicMock()], refused=refused, displayer=displayer
    )

    assert result == "retrieved"
    retrieve.assert_awaited_once()
    displayer.display_chunk.assert_not_awaited()
    kind, message = displayer.display_notice.await_args.args
    assert kind == NoticeKind.SKIPPED_KNOWLEDGE
    assert "do not have access" in message
    assert displayer.display_notice.await_args.kwargs["items"] == ["HR / Salaries"]


async def _retrieve_and_judge(*verdicts) -> MagicMock:
    displayer = MagicMock(display_chunk=AsyncMock(), display_notice=AsyncMock())
    run_context = _run_context()
    config = _config(guarded=True, restrict_to_user_access=True)
    refused = [KnowledgeReference(database="hr", namespace="salaries")]
    for verdict in verdicts:
        await _retrieve(config, MagicMock(), [MagicMock()], refused, displayer, run_context)
        assert await _judge(verdict, config, displayer, run_context) is verdict
    return displayer


@pytest.mark.asyncio
async def test_collections_left_out_are_not_named_when_the_readable_ones_answer_the_question():
    displayer = await _retrieve_and_judge(ContextSufficientAcceptEvent(reason="answered"))

    displayer.display_notice.assert_not_awaited()


@pytest.mark.asyncio
async def test_collections_left_out_are_named_when_the_readable_ones_do_not_answer_the_question():
    displayer = await _retrieve_and_judge(ContextInsufficientRejectEvent(reason="nothing on salaries"))

    displayer.display_notice.assert_awaited_once()
    assert displayer.display_notice.await_args.args[0] == NoticeKind.SKIPPED_KNOWLEDGE
    assert displayer.display_notice.await_args.kwargs["items"] == ["HR / Salaries"]
    assert displayer.display_notice.await_args.kwargs["severity"] == NoticeSeverity.WARNING


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("final_verdict", "notices"),
    [
        (ContextSufficientAcceptEvent(reason="answered"), 0),
        (ContextInsufficientRejectEvent(reason="still nothing"), 1),
    ],
)
async def test_another_search_attempt_waits_for_its_own_verdict(final_verdict, notices: int):
    retry = ContextInsufficientWithQueryEvent(reason="try again", new_query="salary bands")

    displayer = await _retrieve_and_judge(retry, final_verdict)

    assert displayer.display_notice.await_count == notices


@pytest.mark.asyncio
async def test_an_insufficient_answer_names_nothing_when_every_collection_is_readable():
    displayer = MagicMock(display_notice=AsyncMock())
    config = _config(guarded=True, restrict_to_user_access=True)

    await _judge(ContextInsufficientRejectEvent(reason="nothing"), config, displayer, _run_context())

    displayer.display_notice.assert_not_awaited()


@pytest.mark.asyncio
async def test_nothing_is_noted_when_every_collection_is_readable():
    displayer = MagicMock(display_chunk=AsyncMock(), display_notice=AsyncMock())

    await _retrieve(_config(restrict_to_user_access=True), MagicMock(), [MagicMock()], displayer=displayer)

    displayer.display_notice.assert_not_awaited()


def test_existing_profiles_keep_it_off_and_new_ones_start_with_it_on():
    assert _config().restrict_to_user_access is False
    assert RAGAgentConfig.as_form().restrict_to_user_access.value is True
    assert ExpertRAGAgentConfig.as_form().restrict_to_user_access.value is True


def test_the_expert_form_offers_every_rag_field_the_rag_form_does():
    rag_form = RAGAgentConfig.as_form()
    expert_form = ExpertRAGAgentConfig.as_form()

    for field in RAGAgentConfig.model_fields:
        assert repr(getattr(expert_form, field)) == repr(getattr(rag_form, field)), field
