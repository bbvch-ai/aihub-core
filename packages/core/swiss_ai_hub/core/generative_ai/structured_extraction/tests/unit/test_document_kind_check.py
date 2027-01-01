"""The kinds a document must be, judged on its title and opening before anything is extracted."""

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from llama_index.core.prompts.rich import RichPromptTemplate
from pydantic import BaseModel

from swiss_ai_hub.core.generative_ai.structured_extraction.document_extraction_result import DocumentExtractionResult
from swiss_ai_hub.core.generative_ai.structured_extraction.document_kind_match import DocumentKindMatch
from swiss_ai_hub.core.generative_ai.structured_extraction.record_extractor import (
    DOCUMENT_OPENING_TOKENS,
    RecordExtractor,
)
from swiss_ai_hub.core.generative_ai.structured_extraction.tests.unit.test_record_extractor import (
    _SCHEMA,
    _document,
    _invoice,
    _llm_config,
    _rows,
)
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler

pytestmark = pytest.mark.unit

T = LocaleHandler("en")


class _Model:
    """A model that relates the document to each requested kind as told, and extracts the lines it is shown."""

    def __init__(self, relations: dict[str, str | Exception], condition: str = "yes") -> None:
        self.relations = relations
        self.condition = condition
        self.kind_calls: list[dict[str, Any]] = []
        self.extraction_calls: list[dict[str, Any]] = []
        self.settings: dict[str, Any] = {}
        self.llm = Mock()
        self.llm.model_copy = Mock(side_effect=self._copied)
        self.llm.astructured_predict = AsyncMock(side_effect=self._extracted)

    def _copied(self, update: dict[str, Any]) -> Mock:
        self.settings = update
        return Mock(astructured_predict=AsyncMock(side_effect=self._related))

    def _related(self, model: type[BaseModel], _prompt: RichPromptTemplate, **arguments: Any) -> BaseModel:
        self.kind_calls.append(arguments)
        relation = self.relations[arguments["kind"]]
        if isinstance(relation, Exception):
            raise relation
        return model.model_validate({"document_kind": "Franchise Agreement", "relation": relation})

    def _extracted(self, model: type[BaseModel], _prompt: RichPromptTemplate, **arguments: Any) -> BaseModel:
        self.extraction_calls.append(arguments)
        judged = "document_match" in model.model_fields
        match = {"document_match": {"verdict": self.condition, "reason": "Supplier: Acme"}} if judged else {}
        return model.model_validate({**match, "records": _rows(arguments["text"])})

    async def extract(self, kinds: list[str] | None, lines: int = 3, **options: Any) -> DocumentExtractionResult:
        config = _llm_config(max_output_tokens=options.pop("max_output_tokens", 8192))
        return await RecordExtractor.extract(
            _SCHEMA, _document(_invoice(lines)), self.llm, config, T, document_kinds=kinds, **options
        )


@pytest.mark.asyncio
async def test_a_document_of_another_kind_is_skipped_unread_and_named_by_its_own_kind() -> None:
    model = _Model({"rental agreements": "other"})

    result = await model.extract(["rental agreements"])

    assert result.skipped
    assert result.records == []
    assert result.document_match is not None
    assert result.document_match.reason == "Franchise Agreement"
    assert model.extraction_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("relation", "unsure"), [("same", False), ("similar", True), ("unknown", True)])
async def test_a_document_that_may_be_of_the_kind_is_read_whole_and_says_when_it_is_unsure(
    relation: str, unsure: bool
) -> None:
    model = _Model({"rental agreements": relation})

    result = await model.extract(["rental agreements"], lines=300, max_output_tokens=600)

    assert result.window_count > 1
    assert [record.values["position"] for record in result.records] == list(range(1, 301))
    assert result.document_match is not None
    assert result.document_match.unsure is unsure


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("relations", "skipped", "unsure"),
    [
        ({"a": "same", "b": "other"}, True, False),
        ({"a": "similar", "b": "other"}, True, False),
        ({"a": "same", "b": "similar"}, False, True),
        ({"a": "same", "b": "same"}, False, False),
    ],
)
async def test_a_document_must_be_of_every_kind(relations: dict[str, str], skipped: bool, unsure: bool) -> None:
    result = await _Model(dict(relations)).extract(["a", "b"])

    assert result.skipped is skipped
    assert result.document_match is not None
    assert result.document_match.unsure is unsure


@pytest.mark.asyncio
async def test_a_malformed_answer_leaves_the_kind_open_instead_of_losing_the_document() -> None:
    result = await _Model({"rental agreements": ValueError("cut off")}).extract(["rental agreements"])

    assert len(result.records) == 3
    assert result.document_match is not None
    assert result.document_match.unsure


@pytest.mark.asyncio
async def test_a_failing_gateway_raises() -> None:
    model = _Model({"rental agreements": RuntimeError("gateway down")})

    with pytest.raises(RuntimeError, match="gateway down"):
        await model.extract(["rental agreements"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("relation", "condition", "skipped", "unsure"),
    [
        ("same", "yes", False, False),
        ("same", "unsure", False, True),
        ("similar", "yes", False, True),
        ("similar", "no", True, False),
        ("other", "yes", True, False),
    ],
)
async def test_the_kind_and_the_document_condition_both_have_to_hold(
    relation: str, condition: str, skipped: bool, unsure: bool
) -> None:
    model = _Model({"rental agreements": relation}, condition)

    result = await model.extract(["rental agreements"], document_condition="with Hooli")

    assert result.skipped is skipped
    assert result.document_match is not None
    assert result.document_match.unsure is unsure
    assert all(arguments["document_condition"] == "with Hooli" for arguments in model.extraction_calls)


@pytest.mark.asyncio
@pytest.mark.parametrize("kinds", [None, []])
async def test_without_a_kind_the_model_is_asked_nothing_more(kinds: list[str] | None) -> None:
    model = _Model({})

    result = await model.extract(kinds)

    assert model.kind_calls == []
    assert len(model.extraction_calls) == 1
    assert result.document_match is None


@pytest.mark.asyncio
async def test_an_empty_document_is_not_judged() -> None:
    model = _Model({"rental agreements": "other"})

    result = await model.extract(["rental agreements"], lines=0)

    assert not result.skipped
    assert model.kind_calls == []


@pytest.mark.asyncio
async def test_only_the_title_and_the_opening_are_sent() -> None:
    model = _Model({"rental agreements": "other"})

    await model.extract(["rental agreements"], lines=900)

    (sent,) = model.kind_calls
    assert sent["title"] == "Acme invoice"
    assert sent["text"].startswith("Position 1:")
    assert len(sent["text"].split()) <= DOCUMENT_OPENING_TOKENS
    assert model.settings["temperature"] == 0.0


@pytest.mark.asyncio
async def test_the_kind_calls_wait_for_the_callers_limiter() -> None:
    model = _Model({"a": "same", "b": "same"})
    limiter = MagicMock(wraps=asyncio.Semaphore(1))
    entered = 0

    async def enter(_self: Any) -> None:
        nonlocal entered
        entered += 1

    limiter.__aenter__ = enter
    limiter.__aexit__ = AsyncMock(return_value=None)

    await model.extract(["a", "b"], limiter=limiter)

    assert entered == 3


@pytest.mark.parametrize("locale", ["en", "de", "fr", "it"])
def test_the_prompt_shows_the_kind_the_title_and_the_text_and_explains_every_relation(locale: str) -> None:
    prompt = RichPromptTemplate(LocaleHandler(locale)("lib.prompt.structured_extraction.kind_prompt"))

    system, user = prompt.format_messages(kind="Mietverträge", title="scan_17.pdf", text="ein {{ Text }} aus % 1")

    assert "Mietverträge" in (system.content or "")
    assert all(f'"{relation}"' in (system.content or "") for relation in ("same", "similar", "other", "unknown"))
    assert "document_kind" in (system.content or "")
    assert "scan_17.pdf" in (user.content or "")
    assert "ein {{ Text }} aus % 1" in (user.content or "")


def test_the_model_names_the_kind_before_it_relates_it() -> None:
    assert list(DocumentKindMatch.model_json_schema()["properties"]) == ["document_kind", "relation"]
