from typing import Annotated, Literal, Self

from llama_index.core.callbacks import CallbackManager, TokenCountingHandler
from opentelemetry.propagate import inject
from pydantic import Field

from swiss_ai_hub.core.form.constraints import Ge
from swiss_ai_hub.core.form.elements.input_number import InputNumber
from swiss_ai_hub.core.form.elements.model_select import ModelSelect
from swiss_ai_hub.core.form.elements.select import Select
from swiss_ai_hub.core.form.form import Form
from swiss_ai_hub.core.generative_ai.resources.costs.llm_cost_tracker import LLMCostTracker
from swiss_ai_hub.core.generative_ai.resources.models.llm.lite_llm_base import LiteLLMBase
from swiss_ai_hub.core.generative_ai.resources.models.llm.resilient_open_ai_like_embedding import (
    ResilientOpenAILikeEmbedding,
)
from swiss_ai_hub.core.i18n.locale_string import LocaleString
from swiss_ai_hub.core.infrastructure.litellm.lite_llm_proxy_settings import LiteLLMProxySettings


class EmbeddingLLMParameter(Form):
    """
    Parameters specific to embedding models.

    Supports duality pattern: instantiate with FormkitElements for form mode,
    or with primitive values for data mode.
    """

    max_retries: Annotated[
        int | InputNumber,
        Field(description="Maximum number of retries."),
        Ge(0),
    ] = 10
    timeout: Annotated[
        float | InputNumber,
        Field(description="Timeout for each request."),
        Ge(0),
    ] = 60.0
    encoding_format: Annotated[
        Literal["float", "base64"] | None | Select,
        Field(description="Format of the returned embeddings. Defaults to 'float'."),
    ] = "float"
    dimensions: Annotated[
        int | None | InputNumber,
        Field(
            description="Number of dimensions for output embeddings. Supported in text-embedding-3 and later models."
        ),
    ] = None

    @classmethod
    def as_form(cls) -> Self:
        """Factory method to create a form-mode EmbeddingLLMParameter with input elements."""
        return cls(
            max_retries=InputNumber(
                label=LocaleString.from_i18n_path("lib.embedding.config.max_retries.label"),
                help=LocaleString.from_i18n_path("lib.embedding.config.max_retries.help"),
                min=0,
                max=10,
                step=1,
            ),
            timeout=InputNumber(
                label=LocaleString.from_i18n_path("lib.embedding.config.timeout.label"),
                help=LocaleString.from_i18n_path("lib.embedding.config.timeout.help"),
                min=0,
                max=3600,
                step=5,
            ),
            encoding_format=Select(
                label=LocaleString.from_i18n_path("lib.embedding.config.encoding_format.label"),
                help=LocaleString.from_i18n_path("lib.embedding.config.encoding_format.help"),
                options=[
                    {"label": "Float", "value": "float"},
                    {"label": "Base64", "value": "base64"},
                ],
                option_label="label",
                option_value="value",
            ),
            dimensions=InputNumber(
                label=LocaleString.from_i18n_path("lib.embedding.config.dimensions.label"),
                help=LocaleString.from_i18n_path("lib.embedding.config.dimensions.help"),
                min=1,
                max=8192,
                step=1,
            ),
        )


class EmbeddingModelConfig(LiteLLMBase[ResilientOpenAILikeEmbedding]):
    """
    Configuration for an embedding model.

    ### Why EmbeddingModelConfig?
    Embedding models produce vector representations of text. They may have different endpoints
    and possibly fewer parameters compared to chat models. This config ensures each embedding
    model can be integrated uniformly with llama_index and cost tracking.
    """

    model_name: Annotated[str | ModelSelect, Field(description="Name of the embedding model.")]
    default_parameter: Annotated[
        EmbeddingLLMParameter,
        Field(
            description="Default parameters for the embedding model.",
            title="Embedding Parameters",
        ),
    ] = EmbeddingLLMParameter()

    @classmethod
    def as_form(cls, model_name: str | None = None) -> Self:
        """Factory method to create a form-mode EmbeddingModelConfig, its picker preset to `model_name` if given."""
        return cls(
            model_name=ModelSelect(
                label=LocaleString.from_i18n_path("lib.embedding.config.model.label"),
                help=LocaleString.from_i18n_path("lib.embedding.config.model.help"),
                mode="embedding",
                value=model_name,
            ),
            default_parameter=EmbeddingLLMParameter.as_form(),
        )

    def to_llama_index(
        self, extra_headers: dict[str, str] | None = None, api_key: str | None = None
    ) -> tuple[ResilientOpenAILikeEmbedding, LLMCostTracker]:
        config = LiteLLMProxySettings()
        model_info = self.get_model_info()

        token_counter = TokenCountingHandler(tokenizer=self.token_counter)
        cost_tracker = LLMCostTracker(
            token_counter=token_counter,
            embedding_tokens_costs_per_thousand=LLMCostTracker.per_thousand(
                model_info["model_info"].get("input_cost_per_token")
            ),
        )

        default_headers = {}
        inject(default_headers)
        if extra_headers:
            default_headers.update(extra_headers)

        open_ai_like_embedding = ResilientOpenAILikeEmbedding(
            model_name=self.model_name,
            api_base=config.BASE_URL,
            api_key=api_key or config.API_KEY.get_secret_value(),
            max_retries=self.default_parameter.max_retries,
            callback_manager=CallbackManager([token_counter]),
            timeout=self.default_parameter.timeout,
            connect_timeout=config.CONNECT_TIMEOUT_SECONDS,
            default_headers=default_headers,
        )

        return open_ai_like_embedding, cost_tracker
