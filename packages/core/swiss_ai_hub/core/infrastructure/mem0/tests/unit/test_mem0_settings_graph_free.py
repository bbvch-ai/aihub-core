"""Memory runs without a graph store (bbvch-ai/aihub-core-private#541).

mem0 enables its graph branch whenever `graph_store.config` is truthy, so an empty config is what keeps every
memory path off a graph database. Without this, a mem0 default change could silently reintroduce one.
"""

import pytest

from swiss_ai_hub.core.infrastructure.mem0.mem0_settings import Mem0Settings
from swiss_ai_hub.core.infrastructure.mem0.types.memory_search_result import MemorySearchResult


@pytest.fixture
def settings(monkeypatch) -> Mem0Settings:
    monkeypatch.setenv("LITE_LLM_PROXY_BASE_URL", "http://litellm:4000")
    monkeypatch.setenv("LITE_LLM_PROXY_API_KEY", "test-key")
    monkeypatch.setenv("MILVUS_URL", "http://milvus:19530")
    monkeypatch.setenv("MILVUS_DIMENSION", "1024")
    monkeypatch.setenv("MILVUS_ROOT_PASSWORD", "test-pw")
    return Mem0Settings(LLM_NAME="llm", EMBEDDING_MODEL_NAME="embed", RERANKING_MODEL_NAME="rerank")


def test_config_carries_no_graph_store(settings: Mem0Settings) -> None:
    assert not settings.get_config().graph_store.config


def test_memory_search_result_relations_defaults_to_empty() -> None:
    """mem0 omits the `relations` key without a graph store, so the model must not require it."""
    assert MemorySearchResult(results=[]).relations == []
