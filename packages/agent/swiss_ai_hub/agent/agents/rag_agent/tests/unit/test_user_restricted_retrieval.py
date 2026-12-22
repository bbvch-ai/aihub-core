"""With "Restrict to the user's access" on, a RAG run retrieves only from the collections the asking user may read,
and says so when that leaves nothing to search instead of answering as if the documents had no answer. The asking
user's rules arrive as the injected `AccessChecker`, absent on a run without a user. A run started with a scoped API
token is narrowed to the scope whatever the setting (#2653)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.events.agent import (
    CompleteConversationEvent,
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
from swiss_ai_hub.agent.agents.rag_agent.rag_agent import RAGAgent
from swiss_ai_hub.agent.agents.tests.test_task_llm_resolution import _rag_config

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


def _config(**overrides) -> RAGAgentConfig:
    return _rag_config(**overrides).model_copy(update={"retrievers": [HR]})


async def _retrieve(
    config: RAGAgentConfig, access, restricted: list, refused: list | None = None, displayer: MagicMock | None = None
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
            user=None,
            access=access,
        )
    return result, scope, retrieve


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
async def test_collections_left_out_are_named_ahead_of_the_answer():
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
