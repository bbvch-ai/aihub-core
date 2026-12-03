import os
from typing import Annotated

from mem0.configs.base import MemoryConfig
from mem0.configs.rerankers.config import RerankerConfig
from mem0.embeddings.configs import EmbedderConfig
from mem0.llms.configs import LlmConfig
from mem0.vector_stores.configs import VectorStoreConfig
from pydantic import Field

from swiss_ai_hub.core.infrastructure.litellm.lite_llm_proxy_settings import LiteLLMProxySettings
from swiss_ai_hub.core.infrastructure.milvus.milvus_settings import MilvusSettings
from swiss_ai_hub.core.settings.environment_settings import EnvironmentSettings


class Mem0Settings(EnvironmentSettings):
    model_config = EnvironmentSettings.create_settings_config("MEM0_")
    LLM_NAME: Annotated[
        str, Field(description="Name of the LLM to use. Platform default; an agent may override it per profile.")
    ]
    EMBEDDING_MODEL_NAME: Annotated[str, Field(description="Name of the embedding model to use")]
    RERANKING_MODEL_NAME: Annotated[str, Field(description="Name of the reranking model to use")]
    SEARCH_QUERY_EMBEDDING_WINDOW: Annotated[
        int | None,
        Field(
            description="Override for the embedding model's input window, in the model's own tokens. "
            "Set it only when LiteLLM reports no or an incorrect max_input_tokens; None resolves it at "
            "first use. A model that declares aihub_tokenizer in LiteLLM is counted exactly, so queries are "
            "truncated to this window minus its special tokens; for any other model they are counted with "
            "tiktoken, which undercounts the embedder's tokenizer, and truncated to half this value.",
            gt=0,
        ),
    ] = None

    SUPPORT_VISION: Annotated[bool, Field(description="Whether to support vision")] = True
    VISION_DETAIL: Annotated[str, Field(description="Vision details")] = "auto"

    def get_config(
        self,
        custom_fact_extraction_prompt: Annotated[str | None, "How LLM extracts facts from conversations"] = None,
        custom_update_memory_prompt: Annotated[str | None, "How LLM decides to ADD/UPDATE/DELETE memories"] = None,
        llm_name: Annotated[str | None, "Per-agent extraction model; falls back to LLM_NAME when unset"] = None,
    ) -> MemoryConfig:
        litellm = LiteLLMProxySettings()
        milvus = MilvusSettings()
        os.environ["CO_API_URL"] = litellm.BASE_URL
        return MemoryConfig(
            custom_fact_extraction_prompt=custom_fact_extraction_prompt,
            custom_update_memory_prompt=custom_update_memory_prompt,
            llm=LlmConfig(
                provider="openai",
                config={
                    "model": llm_name or self.LLM_NAME,
                    "temperature": 0.2,
                    "max_tokens": 16_000,
                    "api_key": litellm.API_KEY.get_secret_value(),
                    "openai_base_url": litellm.BASE_URL,
                    "enable_vision": self.SUPPORT_VISION,
                    "vision_details": self.VISION_DETAIL,
                },
            ),
            embedder=EmbedderConfig(
                provider="openai",
                config={
                    "model": self.EMBEDDING_MODEL_NAME,
                    "api_key": litellm.API_KEY.get_secret_value(),
                    "openai_base_url": litellm.BASE_URL,
                },
            ),
            vector_store=VectorStoreConfig(
                provider="milvus",
                config={
                    "url": milvus.URL,
                    "token": milvus.get_token(),
                    "db_name": "default",
                    "collection_name": "memories",
                    "embedding_model_dims": milvus.DIMENSION,
                    "metric_type": "COSINE",
                },
            ),
            reranker=RerankerConfig(
                provider="cohere",
                config={
                    "model": self.RERANKING_MODEL_NAME,
                    "api_key": litellm.API_KEY.get_secret_value(),
                    "top_k": 20,
                    "return_documents": False,
                    "max_chunks_per_doc": None,
                },
            ),
        )
