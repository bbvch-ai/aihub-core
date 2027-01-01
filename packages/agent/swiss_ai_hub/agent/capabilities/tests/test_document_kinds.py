"""The kind of document a request or a profile's instructions name ("rental agreements"): the user sees it, every
document is judged on it, and it survives the form, the sample and the search for documents."""

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from swiss_ai_hub.core.events.agent import ExtractRecordsEvent
from swiss_ai_hub.core.generative_ai import (
    DocumentAttribute,
    DocumentAttributeCondition,
    DocumentExtractionResult,
    DocumentKindCheck,
    DocumentMatch,
    DocumentMetadataFilter,
    DocumentType,
    RecordField,
    RecordSchema,
)

from swiss_ai_hub.agent.capabilities.record_extraction.document_condition_text import DocumentConditionText
from swiss_ai_hub.agent.capabilities.record_extraction.document_extraction_requested_event import (
    DocumentExtractionRequestedEvent,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_planner import ExtractionPlanner
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answers import ExtractionRequestAnswers
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_parts import ExtractionRequestParts
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_table import ExtractionTable
from swiss_ai_hub.agent.capabilities.record_extraction.profile_boundary import ProfileBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.profile_condition import ProfileCondition
from swiss_ai_hub.agent.capabilities.record_extraction.read_conditions import ReadConditions
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction import RecordExtraction
from swiss_ai_hub.agent.capabilities.record_extraction.requested_kind import RequestedKind
from swiss_ai_hub.agent.capabilities.record_extraction.sample_awaiting_confirmation import SampleAwaitingConfirmation
from swiss_ai_hub.agent.capabilities.record_extraction.understood_request import UnderstoodRequest
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest
from swiss_ai_hub.agent.capabilities.tests.test_profile_condition import _read
from swiss_ai_hub.agent.capabilities.tests.test_record_extraction_capability import (
    _extract_document,
    _provenance,
    _run,
    _summary,
)
from swiss_ai_hub.agent.capabilities.tests.test_type_boundary import LISTING, _reading, _scope
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

T = AgentLocaleHandler("en")
SCHEMA = RecordSchema(fields=[RecordField(name="party", type="string", description="A party")])
HOSTING = ProfileCondition(kind_condition="hosting agreements", document_types=[DocumentType.CONTRACT])
HOOLI = ProfileCondition(document_condition="only the contracts with Hooli")


def _rental(profile: ProfileCondition | None = None, **fields: Any) -> ExtractionRequestAnswer:
    kind = {"kind_condition": "rental agreements", "profile_condition": profile}
    return _reading(DocumentType.CONTRACT).model_copy(update={**kind, **fields})


def _extraction(reading: ExtractionRequestAnswer) -> ExtractRecordsEvent:
    extraction = WholeScopeRequest.extraction_of(reading, _scope(), LISTING, T)
    assert isinstance(extraction, ExtractRecordsEvent)
    return extraction


class TestCarried:
    def test_the_extraction_judges_the_kind_apart_from_the_other_conditions(self):
        extraction = _extraction(_rental(document_condition="with Hooli"))

        assert extraction.document_kinds == ["rental agreements"]
        assert extraction.document_condition == "with Hooli"

    @pytest.mark.parametrize(
        ("requested", "profile", "kinds"),
        [
            ("rental agreements", HOSTING, ["rental agreements", "hosting agreements"]),
            (None, HOSTING, ["hosting agreements"]),
            ("Hosting Agreements", HOSTING, ["Hosting Agreements"]),
            ("rental agreements", None, ["rental agreements"]),
            (None, None, []),
        ],
    )
    def test_a_document_must_be_of_the_requests_and_the_profiles_kind(
        self, requested: str | None, profile: ProfileCondition | None, kinds: list[str]
    ):
        assert _extraction(_rental(profile, kind_condition=requested)).document_kinds == kinds

    def test_the_kind_reaches_every_documents_run_the_search_and_a_confirmed_sample(self):
        request = _extraction(_rental())
        waiting = SampleAwaitingConfirmation.of(request, SCHEMA, 90)
        restored = SampleAwaitingConfirmation.model_validate(waiting.model_dump(mode="json"))

        assert ExtractionPlanner._run(request, [_summary("a.pdf")], SCHEMA).document_kinds == ["rental agreements"]
        assert ExtractionPlanner._condition(request, T) == "rental agreements"
        assert restored.as_request(RecordExtraction.confirm_sample([])).document_kinds == ["rental agreements"]

    def test_a_sample_stored_before_kinds_still_loads(self):
        stored = SampleAwaitingConfirmation.of(_extraction(_rental()), SCHEMA, 90).model_dump(mode="json")
        del stored["document_kinds"]

        assert SampleAwaitingConfirmation.model_validate(stored).document_kinds == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("kinds", [[], ["rental agreements"]])
    async def test_the_extractor_judges_the_kind_instead_of_the_wider_type(self, kinds: list[str]):
        run = _run(
            file_count=1,
            document_kinds=kinds,
            metadata_filter=DocumentMetadataFilter(
                types=[DocumentType.CONTRACT],
                conditions=[DocumentAttributeCondition(attribute=DocumentAttribute.PARTIES, contains="Hooli")],
            ),
        )
        extract = AsyncMock(return_value=DocumentExtractionResult.succeeded(_provenance(), [], 1))

        await _extract_document(
            extract,
            request=DocumentExtractionRequestedEvent(run=run, document=_summary("a.pdf"), record_schema=SCHEMA),
        )

        assert extract.await_args is not None
        assert extract.await_args.kwargs["document_kinds"] == kinds
        condition = extract.await_args.kwargs["document_condition"]
        assert "Hooli" in condition
        assert ("contract" in condition) is (not kinds)


class TestShown:
    def test_the_form_and_the_understood_request_show_the_kind(self):
        reading = _rental(document_condition="with Hooli")

        assert ExtractionRequestParts.of(reading, T).documents.startswith("rental agreements; with Hooli")
        assert ExtractionRequestParts.named(_rental(document_types=[]))["documents"]
        assert "rental agreements" in UnderstoodRequest.text(reading, _scope(), False, T)

    def test_the_tables_summary_shows_the_kind(self):
        assert ExtractionTable._condition_lines(_run(document_kinds=["rental agreements"]), T) == [
            "**Document condition:** rental agreements"
        ]

    def test_a_kind_the_condition_names_already_is_not_repeated(self):
        text = DocumentConditionText.of("Rental agreements with Hooli", None, T, kinds=["rental agreements"])

        assert text == "Rental agreements with Hooli"

    def test_a_condition_that_only_repeats_the_kind_is_not_judged_a_second_time(self):
        stored = _rental(document_condition="Rental agreements").model_dump()

        assert ExtractionRequestAnswer.model_validate(stored).document_condition is None
        profile = ProfileCondition(kind_condition="NDAs", document_condition="NDAs")
        assert (profile.document_condition, profile.kind_condition) == (None, "NDAs")
        copied = ProfileCondition(kind_condition="NDAs", document_condition="NDAs; from Hooli")
        assert copied.document_condition == "from Hooli"

    @pytest.mark.parametrize(
        ("written", "kept"),
        [
            ("agreements", None),
            ("All contracts", None),
            ("Verträge und Vereinbarungen", None),
            ("tutti gli accordi", None),
            (" ", None),
            ("license agreements", "license agreements"),
            ("Mietverträge", "Mietverträge"),
            ("NDAs", "NDAs"),
        ],
    )
    def test_the_name_of_the_type_itself_is_no_kind(self, written: str, kept: str | None):
        """Every contract is an agreement, yet a judge asked about "agreements" left license agreements out."""
        stored = _rental(kind_condition=written).model_dump()

        assert ExtractionRequestAnswer.model_validate(stored).kind_condition == kept
        assert ProfileCondition(kind_condition=written).kind_condition == kept

    @pytest.mark.parametrize(
        "written",
        ["die Verträge", "der Vertrag", "des contrats", "le contrat", "l'accord", "dei contratti", "gli accordi"],
    )
    def test_an_article_before_the_type_makes_no_kind(self, written: str):
        """Held against "only contratti di locazione", "dei contratti" was refused as another kind."""
        assert ReadConditions.narrower_kind(written) is None

    def test_a_profile_that_names_only_a_kind_is_shown(self):
        assert not ProfileCondition(kind_condition="NDAs").is_empty
        assert ProfileCondition(kind_condition="NDAs").text(T) == "NDAs"


class TestForm:
    def test_dropping_the_document_condition_drops_the_kind_also_after_a_second_reading(self):
        answer = json.dumps(
            {"documents": {"type": "option", "option_index": 1}, "rows": {"type": "other", "text": "only parties"}}
        )

        answers = ExtractionRequestAnswers.of(answer, _rental(), T)

        assert answers.reading.kind_condition is None
        assert answers.applied(_rental()).kind_condition is None

    def test_every_document_typed_as_the_condition_drops_a_kind_the_second_reading_keeps(self):
        """Kimi keeps the kind of the first message in most runs, whatever the prompt says."""
        answers = ExtractionRequestAnswers.of("Document Condition: Every document", _rental(), T)

        assert answers.applied(_rental()).kind_condition is None

    def test_a_kept_kind_is_written_out_for_the_second_reading(self):
        answer = json.dumps({"rows": {"type": "other", "text": "only parties"}})

        assert "rental agreements" in (ExtractionRequestAnswers.of(answer, _rental(), T).correction or "")

    @pytest.mark.parametrize(
        ("written", "kept"),
        [("contracts with Hooli", False), ("every contract", False), ("rental contracts with Hooli", True)],
    )
    @pytest.mark.parametrize("is_dialog", [True, False])
    def test_a_condition_written_over_the_kind_replaces_it(self, written: str, kept: bool, is_dialog: bool):
        """Kimi kept "rental agreements" beside "contracts with Hooli", so every other contract was skipped."""
        answer = {"documents": {"type": "other", "text": written}}
        reply = json.dumps(answer) if is_dialog else f"Document Condition: {written}"

        applied = ExtractionRequestAnswers.of(reply, _rental(), T).applied(_rental())

        assert (applied.kind_condition is not None) is kept

    @pytest.mark.parametrize(
        ("kind", "written"),
        [
            ("contrats de location", "contrats de la société Hooli"),
            ("contratti di locazione", "contratti di Hooli"),
            ("Verträge über die Miete", "die Verträge mit Hooli"),
            ("terms of service", "contracts of Hooli"),
        ],
    )
    def test_an_article_or_preposition_in_both_does_not_keep_the_old_kind(self, kind: str, written: str):
        answers = ExtractionRequestAnswers.of(f"Document Condition: {written}", _rental(kind_condition=kind), T)

        assert answers.applied(_rental(kind_condition=kind)).kind_condition is None

    def test_the_kind_written_over_the_old_one_stays(self):
        answers = ExtractionRequestAnswers.of("Document Condition: franchise agreements", _rental(), T)

        applied = answers.applied(_rental(kind_condition="franchise agreements", profile_conflict="Initech"))

        assert applied.kind_condition == "franchise agreements"
        assert applied.profile_conflict == "Initech"

    @pytest.mark.parametrize(("conflict", "left"), [("rental agreements", None), ("Initech", "Initech")])
    def test_only_the_conflict_of_the_replaced_kind_goes_with_it(self, conflict: str, left: str | None):
        answers = ExtractionRequestAnswers.of("Document Condition: contracts with Hooli", _rental(), T)

        assert answers.applied(_rental(profile_conflict=conflict)).profile_conflict == left

    def test_another_part_written_keeps_the_kind(self):
        answers = ExtractionRequestAnswers.of("Values to extract: parties, rent", _rental(), T)

        assert answers.applied(_rental()).kind_condition == "rental agreements"


class TestRefusal:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("conflict", ["rental agreements", None])
    async def test_another_kind_than_the_profiles_is_refused_with_both_named(self, conflict: str | None):
        """Also when the model that read the request saw no conflict."""
        with patch.object(RequestedKind, "is_another", AsyncMock(return_value=True)):
            reading, _ = await _read(
                "Parties of all rental agreements",
                _rental(profile_conflict=conflict),
                HOSTING,
                "Reads only hosting agreements.",
            )

        assert reading is not None
        refusal = ProfileBoundary.refusal(reading, T) or ""
        assert "hosting agreements" in refusal
        assert "rental agreements" in refusal
        assert "Nothing was read" in refusal

    @pytest.mark.asyncio
    async def test_a_conflict_the_profile_does_not_set_does_not_refuse_the_request(self):
        """Kimi called rental agreements a conflict with a profile that reads all contracts."""
        contracts = ProfileCondition(document_types=[DocumentType.CONTRACT])
        reading, _ = await _read(
            "Parties of all rental agreements",
            _rental(profile_conflict="rental agreements"),
            contracts,
            "Reads only contracts.",
        )

        assert reading is not None
        assert ProfileBoundary.refusal(reading, T) is None

    @pytest.mark.asyncio
    async def test_a_synonym_of_the_profiles_kind_is_no_conflict(self):
        """Kimi called "leases" a conflict with "only rental agreements" in every run."""
        profile = ProfileCondition(kind_condition="leases")
        with patch.object(RequestedKind, "is_another", AsyncMock(return_value=False)):
            reading, _ = await _read(
                "Parties of all rental agreements",
                _rental(profile_conflict="rental agreements"),
                profile,
                "Only leases.",
            )

        assert reading is not None
        assert ProfileBoundary.refusal(reading, T) is None

    @pytest.mark.parametrize(
        ("requested", "fixed", "verdict", "is_another", "calls"),
        [
            ("leases", "rental agreements", "yes", False, 1),
            ("consulting agreements", "service contracts", "unsure", False, 1),
            ("transportation agreements", "hosting agreements", "no", True, 1),
            ("Web hosting  agreements", "hosting agreements", "no", False, 0),
            ("hosting agreements", "web hosting agreements", "no", False, 0),
            ("rental agreement", "Rental agreements", "no", False, 0),
            ("release agreements", "lease agreements", "no", True, 1),
            ("lease agreements", "release agreements", "no", True, 1),
            ("Untermietverträge", "Mietverträge", "yes", False, 1),
            (None, "hosting agreements", "no", None, 0),
            ("hosting agreements", None, "no", None, 0),
        ],
    )
    @pytest.mark.asyncio
    async def test_the_check_a_document_gets_compares_the_two_kinds(
        self, requested: str | None, fixed: str | None, verdict: str, is_another: bool | None, calls: int
    ):
        judge = AsyncMock(return_value=DocumentMatch.model_validate({"verdict": verdict, "reason": "Lease"}))
        with patch.object(DocumentKindCheck, "judge", judge):
            result = await RequestedKind.is_another(requested, fixed, MagicMock(), MagicMock(), None, T)

        assert result is is_another
        assert judge.await_count == calls

    @pytest.mark.parametrize(
        ("kind", "conflict", "profile", "is_another", "kept"),
        [
            ("rental agreements", "all rental agreements", HOSTING, True, "all rental agreements"),
            ("rental agreements", "rental agreements", HOSTING, False, None),
            ("rental agreements", "Hooli", HOSTING, True, "rental agreements"),
            ("rental agreements", None, HOSTING, True, "rental agreements"),
            (None, "all agreements", HOSTING, None, None),
            (None, "Hooli", HOSTING, None, None),
            (
                "rental agreements",
                "rental agreements",
                ProfileCondition(document_types=[DocumentType.CONTRACT]),
                None,
                None,
            ),
            ("rental agreements", "rental agreements", HOOLI, None, None),
            ("rental agreements", "Initech", HOOLI, None, "Initech"),
            ("NDAs", "NDAs", ProfileCondition(document_condition="no NDAs"), None, "NDAs"),
            (None, "Initech", HOOLI, None, "Initech"),
            (None, "Initech", ProfileCondition(rows="lines from Hooli"), None, "Initech"),
        ],
    )
    def test_only_what_the_profile_limits_can_be_contradicted(
        self,
        kind: str | None,
        conflict: str | None,
        profile: ProfileCondition,
        is_another: bool | None,
        kept: str | None,
    ):
        reading = _rental(profile, kind_condition=kind, profile_conflict=conflict)

        assert reading.with_a_conflict_the_profile_sets(is_another).profile_conflict == kept
