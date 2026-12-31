import asyncio
import logging
from collections.abc import Callable, Coroutine
from contextlib import nullcontext
from typing import Any

from llama_index.core.llms import LLM
from llama_index.core.prompts.rich import RichPromptTemplate
from pydantic import BaseModel, ValidationError

from swiss_ai_hub.core.generative_ai.structured_extraction.document_match import DocumentMatch
from swiss_ai_hub.core.generative_ai.structured_extraction.dollar_currency_check import DollarCurrencyCheck
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_record import RecordValue
from swiss_ai_hub.core.generative_ai.structured_extraction.printed_text import PrintedText
from swiss_ai_hub.core.generative_ai.structured_extraction.record_merger import RecordMerger
from swiss_ai_hub.core.generative_ai.structured_extraction.record_schema import RecordSchema
from swiss_ai_hub.core.generative_ai.structured_extraction.text_windows import (
    MIN_WINDOW_TOKENS,
    WINDOW_OVERLAP_RATIO,
    TextWindows,
)
from swiss_ai_hub.core.generative_ai.structured_extraction.vat_rate_check import VatRateCheck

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
        windows: list[str],
        opening: str,
        limiter: asyncio.Semaphore | None,
        token_counter: Callable[[str], list[int]],
        vat_rate_check: VatRateCheck,
        dollar_currency_check: DollarCurrencyCheck,
        printed_only_names: frozenset[str] = frozenset(),
    ) -> None:
        self.llm = llm
        self.records_model = records_model
        self.prompt = prompt
        self.prompt_args = prompt_args
        self.windows = windows
        self.opening = opening
        self.limiter = limiter
        self.token_counter = token_counter
        self.vat_rate_check = vat_rate_check
        self.dollar_currency_check = dollar_currency_check
        self.printed_only_names = printed_only_names
        self.printed_text = PrintedText("\n".join(windows) if printed_only_names else "")
        self.cut_off_tokens: int | None = None

    async def records(self, position: int) -> Records | ValueError:
        """Records of one window, without the all-null ones strict mode lets a model emit for "nothing here"."""
        return await self._records_in(self.windows[position], position, shows_opening=position > 0)

    async def judged(self, judged_model: type[BaseModel]) -> tuple[DocumentMatch, Records] | ValueError:
        """The first window's verdict on the document condition, with its records; `judged_model` is
        `RecordSchema.to_records_model(judged=True)`.

        Only the first window is judged: the start of a document is where its supplier, parties and date stand. When
        it has to be halved, its first half is judged and the rest is read only if the document may meet the
        condition.
        """
        return await self._judged_in(judged_model, self.windows[0])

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

    async def _records_in_halves(self, halves: list[str], position: int, shows_opening: bool) -> Records | ValueError:
        outcomes = await self.side_by_side(
            [self._records_in(half, position, shows_opening or index > 0) for index, half in enumerate(halves)]
        )
        records: list[Records] = []
        for outcome in outcomes:
            if isinstance(outcome, ValueError):
                return outcome
            records.append(outcome)
        return RecordMerger.merge(records)

    async def _judged_in(self, judged_model: type[BaseModel], text: str) -> tuple[DocumentMatch, Records] | ValueError:
        halves = self._halves_before_sending(text)
        if not halves:
            answer = await self._predict(judged_model, self._window_args(text, 0, False, True))
            if not isinstance(answer, ValueError):
                return answer.document_match, self._kept(answer.records)
            halves = self._halves_after(answer, text)
            if not halves:
                return answer
        judged = await self._judged_in(judged_model, halves[0])
        if isinstance(judged, ValueError) or judged[0].fails:
            return judged
        match, first = judged
        rest = await self._records_in_halves(halves[1:], 0, shows_opening=True)
        return rest if isinstance(rest, ValueError) else (match, RecordMerger.merge([first, rest]))

    def _halves_before_sending(self, text: str) -> list[str]:
        if self.cut_off_tokens is None or len(self.token_counter(text)) < self.cut_off_tokens:
            return []
        return self._halves(text)

    def _halves_after(self, answer: ValueError, text: str) -> list[str]:
        if not self._cut_off(answer):
            return []
        tokens = len(self.token_counter(text))
        self.cut_off_tokens = min(tokens, self.cut_off_tokens or tokens)
        halves = self._halves(text)
        if halves:
            logger.info("[extract] answer to a %d-token excerpt was cut off; extracting it in halves", tokens)
        return halves

    def _halves(self, text: str) -> list[str]:
        half_tokens = len(self.token_counter(text)) // 2
        if half_tokens < MIN_WINDOW_TOKENS:
            return []
        overlap_tokens = int(half_tokens * WINDOW_OVERLAP_RATIO)
        # Each half is widened by the overlap, so the overlap does not leave a third, nearly empty piece.
        halves = TextWindows.split(text, half_tokens + overlap_tokens, overlap_tokens, self.token_counter)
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

    def _kept(self, records: list[BaseModel]) -> Records:
        """Rows are dropped on the model's own answer: one left with nothing but an emptied guess is still a row."""
        dumped = [record.model_dump() for record in records]
        kept = [
            self._without_guesses(record)
            for record in dumped
            if not self._ruled_out(record)
            and any(value is not None for name, value in record.items() if name != RecordSchema.MATCH_FIELD)
        ]
        return self.dollar_currency_check.checked(self.vat_rate_check.checked(kept))

    @staticmethod
    def _ruled_out(record: dict[str, RecordValue]) -> bool:
        """The field is free text to the model, which may answer "No." as well."""
        return str(record.get(RecordSchema.MATCH_FIELD)).strip(" .").casefold() == RecordSchema.MATCH_NO

    def _without_guesses(self, record: dict[str, RecordValue]) -> dict[str, RecordValue]:
        """Empties a value nobody defined unless the document prints it, since the model fills it even when told not to.

        Each document is read alone, so such a guess sorts the same item differently from document to document. Done
        before the windows are merged, where two guesses for one row would make it two rows.
        """
        return {
            name: None if name in self.printed_only_names and self._unprinted(value) else value
            for name, value in record.items()
        }

    def _unprinted(self, value: RecordValue) -> bool:
        return isinstance(value, str) and not self.printed_text.has(value)
