"""A retrieval run started with a scoped API token searches only the knowledge the scope names (#2653).

The profile is not narrowed to the user's own access, which it never was: only the scope is new.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.events.agent import RetrieverEvent
from swiss_ai_hub.core.generative_ai import EmbeddingModelConfig, KnowledgeRetrieverConfig
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler
from swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_vector_store_config import MilvusVectorStoreConfig

from swiss_ai_hub.agent.agents.retrieval_agent.configs.retrieval_agent_config import RetrievalAgentConfig
from swiss_ai_hub.agent.agents.retrieval_agent.retrieval_agent import RetrievalAgent

RETRIEVAL_MODULE = "swiss_ai_hub.agent.agents.retrieval_agent.retrieval_agent"
HR = KnowledgeRetrieverConfig(
    embed_model=EmbeddingModelConfig(model_name="embedding/test"),
    vector_store=MilvusVectorStoreConfig(
        collection_name="hr", dimensions=1024, index_namespaces=["policies", "salaries"]
    ),
    retrieve_k=5,
)


def _access(scope: list[str] | None) -> AccessChecker:
    return AccessChecker(["aihub.user.>"], tenant_access_rules=["aihub.user.>"], scope_access_rules=scope)


async def _retrieve(access: AccessChecker | None) -> tuple[RetrieverEvent, MagicMock]:
    with (
        patch(f"{RETRIEVAL_MODULE}.retrieve_nodes", return_value=[]) as retrieve,
        patch(f"{RETRIEVAL_MODULE}.LiteLLMCredentials.for_user", new=AsyncMock(return_value=MagicMock())),
        patch.object(EmbeddingModelConfig, "to_llama_index", return_value=(MagicMock(), None)),
        patch.object(MilvusVectorStoreConfig, "to_llama_index", return_value=MagicMock()),
    ):
        result = await RetrievalAgent().retrieve_step(
            event=MagicMock(question="What is the leave policy?"),
            agent_config=RetrievalAgentConfig.model_construct(retriever=HR),
            displayer=MagicMock(display_thought=AsyncMock()),
            t=LocaleHandler("en"),
            user=None,
            access=access,
        )
    return result, retrieve


@pytest.mark.asyncio
@pytest.mark.parametrize("access", [None, _access(None)], ids=["no-user", "unscoped-user"])
async def test_a_run_without_a_scope_searches_the_whole_profile(access: AccessChecker | None) -> None:
    _, retrieve = await _retrieve(access)

    assert retrieve.call_args.kwargs["index_namespaces"] == ["policies", "salaries"]


@pytest.mark.asyncio
async def test_a_scoped_run_searches_only_the_namespaces_its_scope_names() -> None:
    _, retrieve = await _retrieve(_access(["aihub.user.knowledge.hr.policies"]))

    assert retrieve.call_args.kwargs["index_namespaces"] == ["policies"]


@pytest.mark.asyncio
async def test_a_scope_reaching_none_of_the_profile_searches_nothing() -> None:
    result, retrieve = await _retrieve(_access(["aihub.user.knowledge.finance.>"]))

    retrieve.assert_not_called()
    assert result.nodes == []
