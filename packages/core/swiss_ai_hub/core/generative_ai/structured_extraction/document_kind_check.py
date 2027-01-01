import asyncio
import logging
from typing import Annotated

from llama_index.core.llms import LLM
from llama_index.core.prompts.rich import RichPromptTemplate

from swiss_ai_hub.core.generative_ai.structured_extraction.document_kind_match import DocumentKindMatch
from swiss_ai_hub.core.generative_ai.structured_extraction.document_match import DocumentMatch
from swiss_ai_hub.core.generative_ai.structured_extraction.extraction_window_call import ExtractionWindowCall
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler

logger = logging.getLogger(__name__)

# The answer is a title and one word; the cap bounds what a strict-mode stall can cost and still leaves room for a model
# that reasons first.
KIND_MAX_TOKENS = 1024


class DocumentKindCheck:
    """Whether a document is of the kind a request names, judged on its title and opening in a call of its own.

    Asked in the call that also extracts, a model told that one record is one transportation agreement called a
    distributor agreement "a type of transportation agreement" to have a record to return. This call returns no
    records, and it is short, so a document of another kind costs less than its first window would.
    """

    @staticmethod
    async def judge(
        requested_kinds: Annotated[list[str], "The kinds the document must be, e.g. the request's and the profile's"],
        title: str,
        opening: Annotated[str, "The start of the document, where its heading stands"],
        llm: LLM,
        limiter: asyncio.Semaphore,
        t: LocaleHandler,
    ) -> DocumentMatch:
        """The verdict that decides: a kind the document clearly is not, else one it may not be. A malformed answer
        leaves the kind open, so the document is read and marked for checking rather than lost."""
        prompt = RichPromptTemplate(t("lib.prompt.structured_extraction.kind_prompt"))
        deterministic = llm.model_copy(update={"temperature": 0.0, "max_tokens": KIND_MAX_TOKENS})

        async def ask(kind: str) -> DocumentMatch:
            async with limiter:
                try:
                    answer = await deterministic.astructured_predict(
                        DocumentKindMatch, prompt, kind=kind, title=title, text=opening
                    )
                except ValueError as malformed_output:
                    logger.warning("[extract] kind of %s left open: %s", title, type(malformed_output).__name__)
                    return DocumentMatch(verdict="unsure", reason=type(malformed_output).__name__)
            return answer.as_match

        matches = await ExtractionWindowCall.side_by_side([ask(kind) for kind in requested_kinds])
        return next(
            (match for match in matches if match.fails), next((match for match in matches if match.unsure), matches[0])
        )
