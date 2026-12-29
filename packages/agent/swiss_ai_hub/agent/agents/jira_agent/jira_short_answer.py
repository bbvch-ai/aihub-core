from typing import Annotated, ClassVar

from llama_index.core.llms import LLM


class JiraShortAnswer:
    """The output limit of a call whose answer is short: a query, or a yes or no. It is far above such an answer
    because thinking counts toward it, and not every model lets us switch thinking off: with 1,024 tokens a model could
    use up the limit before it wrote anything, and with 4,096 it still did now and then."""

    MOST_TOKENS: ClassVar[int] = 8192

    @classmethod
    def limit(cls, llm: Annotated[LLM, "The profile's model, whose limit is its own until now"]) -> None:
        llm.max_tokens = min(cls.MOST_TOKENS, llm.max_tokens or cls.MOST_TOKENS)
