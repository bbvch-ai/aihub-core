import asyncio
import logging
from collections.abc import Callable, Coroutine
from contextlib import nullcontext
from typing import Any

from llama_index.core.llms import LLM
from llama_index.core.prompts.rich import RichPromptTemplate
from pydantic import BaseModel, ValidationError

from swiss_ai_hub.core.generative_ai.structured_extraction.document_match import DocumentMatch
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_record import RecordValue
from swiss_ai_hub.core.generative_ai.structured_extraction.record_merger import RecordMerger
from swiss_ai_hub.core.generative_ai.structured_extraction.record_schema import RecordSchema
from swiss_ai_hub.core.generative_ai.structured_extraction.text_window import TextWindow
from swiss_ai_hub.core.generative_ai.structured_extraction.text_windows import (
    MIN_WINDOW_TOKENS,
    WINDOW_OVERLAP_RATIO,
    TextWindows,
)

logger = logging.getLogger(__name__)

Records = list[dict[str, RecordValue]]


class ExtractionWindowCall:
    """One document's windows, each extracted by one model call, so the windows can run side by side.

    Each window is sent with the document's opening rather than with what earlier windows yielded, so the calls are
    independent and their order does not change the records. A malformed answer comes back as the `ValueError` it
    raised, for the extractor to fail the document with; infrastructure errors raise.

    An answer cut off at the model's output limit is not malformed but too long: a window of dense table rows yields
    more JSON than the output limit holds. Such a window is extracted again in halves, down to `MIN_WINDOW_TOKENS`, and
    every later text at least as long as one already cut off is halved before it is sent, since the same document
    would cut it off too.
    """

    def __init__(
        self,
        llm: LLM,
        records_model: type[BaseModel],
        prompt: RichPromptTemplate,
        prompt_args: dict[str, Any],
        windows: list[TextWindow],
        opening: str,
        limiter: asyncio.Semaphore | None,
        token_counter: Callable[[str], list[int]],
    ) -> None:
        self.llm = llm
        self.records_model = records_model
        self.prompt = prompt
        self.prompt_args = prompt_args
        self.windows = windows
        self.opening = opening
        self.limiter = limiter
        self.token_counter = token_counter
        self.cut_off_tokens: int | None = None

    async def records(self, position: int) -> Records | ValueError:
        """Records of one window, without the all-null ones strict mode lets a model emit for "nothing here"."""
        return await self._records_in(self.windows[position].text, position, shows_opening=position > 0)

    async def judged(self, judged_model: type[BaseModel]) -> tuple[DocumentMatch, Records] | ValueError:
        """The first window's verdict on the document condition, with its records; `judged_model` is
        `RecordSchema.to_records_model(judged=True)`.

        Only the first window is judged: the start of a document is where its supplier, parties and date stand. When
        it has to be halved, its first half is judged and the rest is read only if the document may meet the
        condition.
        """
        return await self._judged_in(judged_model, self.windows[0].text)

    async def _records_in(self, text: str, position: int, shows_opening: bool) -> Records | ValueError:
        halves = self._halves_before_sending(text)
        if not halves:
            answer = await self._predict(self.records_model, self._window_args(text, position, shows_opening, False))
            if not isinstance(answer, ValueError):
                return self._kept(answer.records)
            halves = self._halves_after(answer, text)
            if not halves:
                return answer
        return await self._records_in_halves(halves, position, shows_opening)

    async def _records_in_halves(
        self, halves: list[TextWindow], position: int, shows_opening: bool
    ) -> Records | ValueError:
        outcomes = await self.side_by_side(
            [self._records_in(half.text, position, shows_opening or index > 0) for index, half in enumerate(halves)]
        )
        records: list[Records] = []
        for outcome in outcomes:
            if isinstance(outcome, ValueError):
                return outcome
            records.append(outcome)
        return RecordMerger.merge(records, halves)

    async def _judged_in(self, judged_model: type[BaseModel], text: str) -> tuple[DocumentMatch, Records] | ValueError:
        halves = self._halves_before_sending(text)
        if not halves:
            answer = await self._predict(judged_model, self._window_args(text, 0, False, True))
            if not isinstance(answer, ValueError):
                return answer.document_match, self._kept(answer.records)
            halves = self._halves_after(answer, text)
            if not halves:
                return answer
        judged = await self._judged_in(judged_model, halves[0].text)
        if isinstance(judged, ValueError) or judged[0].fails:
            return judged
        match, first = judged
        rest = await self._records_in_halves(halves[1:], 0, shows_opening=True)
        if isinstance(rest, ValueError):
            return rest
        rest_of_text = TextWindow(text="\n".join(half.text for half in halves[1:]), repeated=halves[1].repeated)
        return match, RecordMerger.merge([first, rest], [halves[0], rest_of_text])

    def _halves_before_sending(self, text: str) -> list[TextWindow]:
        if self.cut_off_tokens is None or len(self.token_counter(text)) < self.cut_off_tokens:
            return []
        return self._halves(text)

    def _halves_after(self, answer: ValueError, text: str) -> list[TextWindow]:
        if not self._cut_off(answer):
            return []
        tokens = len(self.token_counter(text))
        self.cut_off_tokens = min(tokens, self.cut_off_tokens or tokens)
        halves = self._halves(text)
        if halves:
            logger.info("[extract] answer to a %d-token excerpt was cut off; extracting it in halves", tokens)
        return halves

    def _halves(self, text: str) -> list[TextWindow]:
        half_tokens = len(self.token_counter(text)) // 2
        if half_tokens < MIN_WINDOW_TOKENS:
            return []
        overlap_tokens = int(half_tokens * WINDOW_OVERLAP_RATIO)
        # Each half has room for the text it may repeat and as much again, because halves break at line ends and the
        # last lines would otherwise be left as a third, nearly empty piece.
        halves = TextWindows.split(text, half_tokens + 2 * overlap_tokens, overlap_tokens, self.token_counter)
        return halves if len(halves) > 1 else []

    @staticmethod
    def _cut_off(answer: ValueError) -> bool:
        """JSON ending mid-value is what a model returns when its output limit comes before the end of the list."""
        return isinstance(answer, ValidationError) and any(
            detail["type"] == "json_invalid" and str(detail.get("ctx", {}).get("error", "")).startswith("EOF")
            for detail in answer.errors()
        )

    @staticmethod
    async def side_by_side[T](calls: list[Coroutine[Any, Any, T]]) -> list[T]:
        try:
            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(call) for call in calls]
        except ExceptionGroup as failed_calls:
            # The group cancelled the other calls; callers expect the infrastructure error itself, as before the
            # calls ran side by side.
            raise failed_calls.exceptions[0] from failed_calls
        return [task.result() for task in tasks]

    async def _predict(self, model: type[BaseModel], window_args: dict[str, Any]) -> Any | ValueError:
        async with self.limiter or nullcontext():
            try:
                return await self.llm.astructured_predict(model, self.prompt, **window_args)
            except ValueError as malformed_output:
                return malformed_output

    def _window_args(self, text: str, position: int, shows_opening: bool, judging: bool) -> dict[str, Any]:
        """Only a judged call sees the document condition, so the other windows extract exactly as without one."""
        return {
            **self.prompt_args,
            "document_condition": self.prompt_args.get("document_condition", "") if judging else "",
            "text": text,
            "position": position + 1,
            "total": len(self.windows),
            "opening": self.opening if shows_opening else "",
        }

    @staticmethod
    def _kept(records: list[BaseModel]) -> Records:
        dumped = [record.model_dump() for record in records]
        return [
            record
            for record in dumped
            if any(value is not None for name, value in record.items() if name != RecordSchema.MATCH_FIELD)
        ]
