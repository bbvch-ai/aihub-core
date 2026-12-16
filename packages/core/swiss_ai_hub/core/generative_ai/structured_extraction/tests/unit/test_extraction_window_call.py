import asyncio
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import BaseModel, ValidationError

from swiss_ai_hub.core.generative_ai.structured_extraction.record_extractor import RecordExtractor
from swiss_ai_hub.core.generative_ai.structured_extraction.tests.unit.test_record_extractor import (
    _SCHEMA,
    _document,
    _invoice,
    _judging_llm,
    _llm_config,
    _reading_llm,
    _rows,
)
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler

pytestmark = pytest.mark.unit

_HEADER = "Invoice INV-7 from Acme AG."


def _parse_error(records_model: type[BaseModel], answer: str) -> ValidationError:
    try:
        records_model.model_validate_json(answer)
    except ValidationError as error:
        return error
    raise AssertionError(f"{answer!r} parsed")


def _limited_llm(max_rows: int, verdict: str | None = None) -> Mock:
    """As `_reading_llm`, but an excerpt with more than `max_rows` lines is answered as a model at its output limit
    answers: JSON that ends mid-value."""
    faithful = _judging_llm(verdict) if verdict else _reading_llm()

    async def answer(records_model: type[BaseModel], prompt: Any, **window_args: Any) -> BaseModel:
        if len(_rows(window_args["text"])) > max_rows:
            raise _parse_error(records_model, '{"records": [{"position": 1, "amount": 10')
        return await faithful.astructured_predict(records_model, prompt, **window_args)

    llm = Mock()
    llm.astructured_predict = AsyncMock(side_effect=answer)
    return llm


def _cut_off_answers(llm: Mock, max_rows: int) -> int:
    return sum(len(_rows(call.kwargs["text"])) > max_rows for call in llm.astructured_predict.await_args_list)


@pytest.mark.asyncio
async def test_a_window_whose_answer_was_cut_off_is_extracted_in_halves_with_every_record_once() -> None:
    llm = _limited_llm(max_rows=80)

    result = await RecordExtractor.extract(_SCHEMA, _document(_invoice(300)), llm, _llm_config(), LocaleHandler("en"))

    assert result.window_count == 1
    assert not result.failed
    assert [record.values["position"] for record in result.records] == list(range(1, 301))


@pytest.mark.asyncio
async def test_an_answer_cut_off_even_in_the_smallest_halves_fails_the_document() -> None:
    llm = _limited_llm(max_rows=0)

    result = await RecordExtractor.extract(_SCHEMA, _document(_invoice(300)), llm, _llm_config(), LocaleHandler("en"))

    assert result.failed
    assert result.records == []
    assert "EOF while parsing" in result.failure_reason
    assert llm.astructured_predict.await_count < 16


@pytest.mark.asyncio
async def test_a_malformed_answer_that_was_not_cut_off_is_not_extracted_again() -> None:
    async def answer(records_model: type[BaseModel], _prompt: Any, **_window_args: Any) -> BaseModel:
        raise _parse_error(records_model, '{"records": [} ')

    llm = Mock()
    llm.astructured_predict = AsyncMock(side_effect=answer)

    result = await RecordExtractor.extract(_SCHEMA, _document(_invoice(300)), llm, _llm_config(), LocaleHandler("en"))

    assert result.failed
    assert llm.astructured_predict.await_count == 1


@pytest.mark.asyncio
async def test_later_windows_as_long_as_one_cut_off_are_halved_before_they_are_sent() -> None:
    llm = _limited_llm(max_rows=120)

    result = await RecordExtractor.extract(
        _SCHEMA, _document(_invoice(900)), llm, _llm_config(max_output_tokens=2400), LocaleHandler("en")
    )

    assert result.window_count > 3
    assert not result.failed
    assert [record.values["position"] for record in result.records] == list(range(1, 901))
    assert _cut_off_answers(llm, max_rows=120) < result.window_count


@pytest.mark.asyncio
async def test_halves_after_the_start_of_the_document_are_shown_its_opening() -> None:
    llm = _limited_llm(max_rows=80)

    await RecordExtractor.extract(
        _SCHEMA, _document(f"{_HEADER}\n\n{_invoice(300)}"), llm, _llm_config(), LocaleHandler("en")
    )

    calls = llm.astructured_predict.await_args_list
    answered = [call.kwargs for call in calls if len(_rows(call.kwargs["text"])) <= 80]
    at_start = [window_args for window_args in answered if window_args["text"].startswith(_HEADER)]
    later = [window_args for window_args in answered if not window_args["text"].startswith(_HEADER)]
    assert [window_args["opening"] for window_args in at_start] == [""]
    assert later
    assert all(window_args["opening"].startswith(_HEADER) for window_args in later)


@pytest.mark.asyncio
async def test_a_cut_off_judged_window_failing_the_condition_is_judged_on_its_first_half_only() -> None:
    llm = _limited_llm(max_rows=80, verdict="no")

    result = await RecordExtractor.extract(
        _SCHEMA,
        _document(_invoice(300)),
        llm,
        _llm_config(),
        LocaleHandler("en"),
        limiter=asyncio.Semaphore(4),
        document_condition="only invoices from Hooli",
    )

    assert result.skipped
    answered = [call for call in llm.astructured_predict.await_args_list if len(_rows(call.kwargs["text"])) <= 80]
    assert len(answered) == 1
    assert answered[0].kwargs["text"].startswith("Position 1:")


@pytest.mark.asyncio
async def test_a_cut_off_judged_window_meeting_the_condition_yields_every_record_once() -> None:
    llm = _limited_llm(max_rows=80, verdict="yes")

    result = await RecordExtractor.extract(
        _SCHEMA,
        _document(_invoice(300)),
        llm,
        _llm_config(),
        LocaleHandler("en"),
        limiter=asyncio.Semaphore(4),
        document_condition="only invoices from Hooli",
    )

    assert not result.failed
    assert result.document_match.verdict == "yes"
    assert [record.values["position"] for record in result.records] == list(range(1, 301))
