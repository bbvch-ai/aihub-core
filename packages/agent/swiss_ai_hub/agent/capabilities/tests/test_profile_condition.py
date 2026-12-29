"""The condition in a profile's instructions, joined to every request by code, and the refusal of a request that
contradicts it (aihub-core-private#609)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.events.agent import ExtractRecordsEvent
from swiss_ai_hub.core.generative_ai import (
    DocumentAttribute,
    DocumentAttributeCondition,
    DocumentType,
    LLMConfig,
)

from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.profile_boundary import ProfileBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.profile_condition import ProfileCondition
from swiss_ai_hub.agent.capabilities.record_extraction.profile_instruction_reading import ProfileInstructionReading
from swiss_ai_hub.agent.capabilities.record_extraction.understood_request import UnderstoodRequest
from swiss_ai_hub.agent.capabilities.record_extraction.unreadable_profile_instructions_error import (
    UnreadableProfileInstructionsError,
)
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest
from swiss_ai_hub.agent.capabilities.tests.test_type_boundary import LISTING, _reading, _scope
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

T = AgentLocaleHandler("en")
WHOLE = "swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request"
LLM = LLMConfig(model_name="text-generation/dummy")
INSTRUCTIONS = "Only invoices from Globex Systems AG."


def _party(name: str) -> DocumentAttributeCondition:
    return DocumentAttributeCondition(attribute=DocumentAttribute.PARTIES, contains=name)


GLOBEX = ProfileCondition(
    document_condition="from Globex Systems AG", attribute_conditions=[_party("Globex Systems AG")]
)


def _request(profile: ProfileCondition | None = GLOBEX, **fields: object) -> ExtractionRequestAnswer:
    return _reading().model_copy(update={"profile_condition": profile, **fields})


async def _read(
    message: str, reading: ExtractionRequestAnswer | None, profile: ProfileCondition | None, instructions: str | None
) -> tuple[ExtractionRequestAnswer | None, AsyncMock]:
    ask_profile = AsyncMock(return_value=profile)
    with (
        patch(f"{WHOLE}.ExtractionRequestReading.ask", AsyncMock(return_value=reading)),
        patch(f"{WHOLE}.ProfileInstructionReading.ask", ask_profile),
    ):
        history = [ChatMessage(role=MessageRole.USER, content=message)]
        result = await WholeScopeRequest.read(
            history, _scope(), LISTING, LLM, instructions, False, MagicMock(), None, T
        )
    return result, ask_profile


class TestJoining:
    def test_another_supplier_in_the_request_never_replaces_the_profiles(self):
        reading = _request(
            document_condition="from Initech Solutions",
            attribute_conditions=[_party("Initech Solutions")],
            instructions=None,
        )

        extraction = WholeScopeRequest.extraction_of(reading, _scope(), LISTING, T)

        assert isinstance(extraction, ExtractRecordsEvent)
        assert extraction.selection is not None
        assert extraction.selection.metadata_filter is not None
        assert extraction.selection.metadata_filter.conditions == [
            _party("Globex Systems AG"),
            _party("Initech Solutions"),
        ]
        assert extraction.document_condition == (
            "from Initech Solutions, and at the same time (set by the profile): from Globex Systems AG"
        )

    def test_a_request_without_a_condition_gets_the_profiles(self):
        assert _request().bounded_document_condition(T) == "from Globex Systems AG"

    def test_a_request_condition_stated_only_as_a_value_still_reaches_the_judge(self):
        condition = _request(attribute_conditions=[_party("Hooli")]).bounded_document_condition(T) or ""

        assert "Hooli" in condition
        assert "Globex Systems AG" in condition

    @pytest.mark.parametrize("profile", [None, ProfileCondition()])
    def test_without_a_profile_condition_the_request_is_extracted_as_read(self, profile: ProfileCondition | None):
        reading = _request(profile, document_condition="from Hooli", document_types=[DocumentType.INVOICE])

        assert reading.bounded_document_condition(T) == "from Hooli"
        assert reading.bounded_filter == reading.metadata_filter
        assert reading.bounded_rows(T) is None

    def test_row_conditions_are_joined_too(self):
        profile = ProfileCondition(rows="only hardware")

        assert _request(profile).bounded_rows(T) == "only hardware"
        joined = _request(profile, instructions="above CHF 100").bounded_rows(T) or ""
        assert "above CHF 100" in joined
        assert "only hardware" in joined

    @pytest.mark.parametrize(
        ("requested", "kept"),
        [
            ([], [DocumentType.CONTRACT]),
            ([DocumentType.CONTRACT, DocumentType.INVOICE], [DocumentType.CONTRACT]),
            ([DocumentType.INVOICE], [DocumentType.CONTRACT]),
        ],
        ids=["none-named", "one-allowed", "none-allowed"],
    )
    def test_requested_types_only_narrow_the_profiles(self, requested: list[DocumentType], kept: list[DocumentType]):
        reading = _request(ProfileCondition(document_types=[DocumentType.CONTRACT]), document_types=requested)

        assert reading.bounded_filter is not None
        assert reading.bounded_filter.types == kept

    def test_the_model_reading_the_request_cannot_write_the_profiles_condition(self):
        assert "profile_condition" not in ExtractionRequestAnswer.model_json_schema()["properties"]

    def test_the_profiles_condition_survives_storage_between_steps(self):
        stored = _request().model_dump(mode="json")

        assert ExtractionRequestAnswer.model_validate(stored).profile_condition == GLOBEX


class TestRefusal:
    def test_a_contradiction_reads_nothing_and_names_both_sides(self):
        refusal = ProfileBoundary.refusal(_request(profile_conflict="Initech Solutions"), T) or ""

        assert "from Globex Systems AG" in refusal
        assert "Initech Solutions" in refusal
        assert "Nothing was read" in refusal

    def test_a_type_the_profiles_instructions_leave_out_is_refused(self):
        reading = _request(
            ProfileCondition(document_types=[DocumentType.CONTRACT]), document_types=[DocumentType.INVOICE]
        )

        assert "invoice" in (ProfileBoundary.refusal(reading, T) or "")

    @pytest.mark.parametrize("profile", [None, ProfileCondition()])
    def test_without_a_profile_condition_nothing_is_refused(self, profile: ProfileCondition | None):
        assert ProfileBoundary.refusal(_request(profile, profile_conflict="Initech Solutions"), T) is None

    def test_a_request_that_fits_goes_ahead(self):
        assert ProfileBoundary.refusal(_request(document_condition="only signed versions"), T) is None


class TestReading:
    @pytest.mark.asyncio
    async def test_the_instructions_are_read_apart_and_a_conflict_the_user_wrote_is_kept(self):
        reading, ask_profile = await _read(
            "all invoices from Initech Solutions.",
            _request(None, profile_conflict="initech solutions"),
            GLOBEX,
            INSTRUCTIONS,
        )

        assert reading is not None
        assert reading.profile_condition == GLOBEX
        assert reading.profile_conflict == "initech solutions"
        assert ask_profile.await_args is not None
        assert ask_profile.await_args.args[0] == INSTRUCTIONS

    @pytest.mark.asyncio
    async def test_a_conflict_the_user_never_wrote_is_dropped(self):
        reading, _ = await _read("all invoices", _request(None, profile_conflict="any party"), GLOBEX, INSTRUCTIONS)

        assert reading is not None
        assert reading.profile_conflict is None
        assert reading.bounded_document_condition(T) == "from Globex Systems AG"

    @pytest.mark.parametrize(
        ("conflict", "message"),
        [("Initech AG", "contracts with initech"), ("Mueller", "contracts with Müller")],
        ids=["suffix", "spelling"],
    )
    def test_a_conflict_named_in_another_form_is_not_refused_but_still_bounded_and_shown(
        self, conflict: str, message: str
    ):
        reading = _request(profile_conflict=conflict).with_a_conflict_the_user_wrote(message)

        assert ProfileBoundary.refusal(reading, T) is None
        assert reading.bounded_document_condition(T) == "from Globex Systems AG"
        assert "**Condition from the profile:** from Globex Systems AG" in UnderstoodRequest.text(
            reading, _scope(), False, T
        )

    @pytest.mark.asyncio
    async def test_instructions_that_cannot_be_read_stop_the_request_instead_of_widening_it(self):
        with pytest.raises(UnreadableProfileInstructionsError):
            await _read("all invoices", _request(None), None, INSTRUCTIONS)

    @pytest.mark.asyncio
    async def test_without_instructions_no_second_call_is_made(self):
        reading, ask_profile = await _read("all invoices", _request(None), None, None)

        assert reading is not None
        ask_profile.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("locale", ["en", "de", "fr", "it"])
    async def test_the_prompt_names_every_field_and_an_unusable_answer_is_none(self, locale: str):
        t = AgentLocaleHandler(locale)
        prompt = t("agent.record_extraction.prompt.read_profile")
        assert all(field in prompt for field in ProfileCondition.model_fields)
        llm = MagicMock()
        llm.model_copy.return_value.astructured_predict = AsyncMock(side_effect=ValueError("cut off"))
        config = MagicMock()
        config.cost_reporting_llm.return_value.__aenter__ = AsyncMock(return_value=llm)
        config.cost_reporting_llm.return_value.__aexit__ = AsyncMock(return_value=None)

        assert await ProfileInstructionReading.ask(INSTRUCTIONS, "", config, MagicMock(), None, t) is None

    def test_a_type_only_implied_and_a_value_the_rows_carry_are_dropped(self):
        condition = ProfileCondition(
            document_types=[DocumentType.CONTRACT], attribute_conditions=[_party("Hooli")], rows="lines from Hooli"
        ).as_stated_in("Only lines from Hooli.")

        assert condition == ProfileCondition(rows="lines from Hooli")

    def test_values_the_catalog_does_not_hold_are_dropped(self):
        condition = ProfileCondition.model_validate(
            {"document_types": ["retired"], "attribute_conditions": [{"attribute": "made_up", "contains": "x"}]}
        )

        assert condition.is_empty


class TestUnderstood:
    @pytest.mark.parametrize(
        ("locale", "label"),
        [
            ("en", "Condition from the profile:"),
            ("de", "Bedingung aus dem Profil:"),
            ("fr", "Condition du profil :"),
            ("it", "Condizione dal profilo:"),
        ],
    )
    def test_the_profiles_condition_is_always_shown_on_a_line_of_its_own(self, locale: str, label: str):
        text = UnderstoodRequest.text(_request(), _scope(), False, AgentLocaleHandler(locale))

        assert f"- **{label}** from Globex Systems AG" in text

    def test_no_line_without_a_condition(self):
        assert "from the profile" not in UnderstoodRequest.text(_request(ProfileCondition()), _scope(), False, T)
