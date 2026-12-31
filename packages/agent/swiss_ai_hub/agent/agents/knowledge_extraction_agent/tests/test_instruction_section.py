"""The Instruction section states what a profile is for: its instructions, the one document type it reads and its
table's columns (#573, step 7). A profile with a type reads only documents classified as it; a profile stored before
the section existed keeps its types and columns, but only the section's prompt is ever read as instructions."""

from typing import Any

import pytest
from swiss_ai_hub.core.form import (
    ColumnSelect,
    DocumentTypeSelect,
    Form,
    Group,
    LocaleInput,
    transform_formkit_arrays,
)
from swiss_ai_hub.core.generative_ai import DocumentType, DocumentTypeCatalog
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent_config import (
    KnowledgeExtractionAgentConfig,
)
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.profile_instruction_config import ProfileInstructionConfig
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.tests.test_selection_from_the_prompt import (
    DOCUMENTS,
    _config,
    _reading,
    _Run,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest

_FORM = KnowledgeExtractionAgentConfig.as_form()
_SOURCE = {"vector_store": {"collection_name": "finance", "index_namespaces": ["invoices"], "all_namespaces": False}}
_CONTRACT_COLUMNS = "Date, Reference number, Issuer, Recipient, Total amount, Currency, Period, Related references, "
_CONTRACT_COLUMNS += "Notice period, Jurisdiction"


def _stored(**fields: Any) -> dict[str, Any]:
    return {
        "agent_id": "contract-tables",
        "name": {"en": "Contract tables"},
        "description": {"en": "Tables from the contracts."},
        "icon": "mdi:table-search",
        "llm": {"model_name": "text-generation/dummy"},
        "knowledge_tool": {"sources": [_SOURCE]},
        "record_extraction": {"extraction_model_name": "text-generation/dummy"},
        **fields,
    }


def _loaded(stored: dict[str, Any]) -> KnowledgeExtractionAgentConfig:
    """As the dispatcher loads a profile: the stored inputs over the form's fixed values."""
    merged = Form.deep_merge(_FORM.get_non_configurable_values(), stored)
    return KnowledgeExtractionAgentConfig.model_validate(transform_formkit_arrays(merged))


def _section() -> Group:
    return next(element for element in _FORM.to_formkit_form() if element.name == "instruction")


class TestForm:
    def test_the_section_is_switched_on_by_default(self):
        section = _section()

        assert section.nullable is True
        assert section.default_enabled is True

    def test_it_holds_the_prompt_the_one_type_and_the_columns(self):
        children = {child.name: child for child in _section().children}

        assert list(children) == ["prompt", "document_type", "columns"]
        assert isinstance(children["prompt"], LocaleInput)
        assert children["prompt"].value["en"].startswith("Copy each value exactly")
        assert isinstance(children["document_type"], DocumentTypeSelect)
        assert children["document_type"].required is True
        assert children["document_type"].nullable is not True
        assert isinstance(children["columns"], ColumnSelect)
        assert children["columns"].required is False
        assert children["columns"].nullable is not True

    def test_the_type_reads_the_forms_collections_and_the_columns_follow_the_type(self):
        children = {child.name: child for child in _section().children}

        assert children["document_type"].collections_ref == "knowledge_tool.sources"
        assert children["columns"].type_ref == "instruction.document_type"

    def test_every_type_but_other_is_offered_in_the_users_language(self):
        options = _FORM.instruction.document_type.in_locale(LocaleHandler("de")).options
        contract = next(option for option in options if option["value"] == "contract")

        assert len(options) == len(DocumentType) - 1
        assert "other" not in [option["value"] for option in options]
        assert contract == {"value": "contract", "label": "Vertrag"}

    def test_the_columns_offer_each_types_columns_one_by_one_in_the_users_language(self):
        columns_by_type = _FORM.instruction.columns.in_locale(LocaleHandler("de")).columns_by_type

        assert set(columns_by_type) == {kind.value for kind in DocumentType if kind is not DocumentType.OTHER}
        assert columns_by_type["contract"][:2] == ["Datum", "Referenznummer"]
        assert all(isinstance(column, str) for columns in columns_by_type.values() for column in columns)

    def test_the_old_places_no_longer_offer_types_instructions_or_columns(self):
        assert _FORM.knowledge_documents.document_types == []
        assert "instructions" not in KnowledgeExtractionAgentConfig.model_fields
        assert _FORM.record_extraction.columns == ""


class TestDefaultColumns:
    def test_they_are_the_values_ingestion_records_for_the_type_without_the_derived_parties(self):
        columns = [column.en for column in ProfileInstructionConfig.default_columns(DocumentType.CONTRACT)]

        assert ", ".join(columns) == _CONTRACT_COLUMNS
        assert "Parties" not in columns
        recorded = [d for d in DocumentTypeCatalog.applicable(DocumentType.CONTRACT) if not d.is_derived]
        assert len(columns) == len(recorded)


class TestLoading:
    def test_a_picked_type_becomes_the_profiles_only_type_and_its_default_columns(self):
        config = _loaded(
            _stored(instruction={"prompt": {"en": "Contracts are filed by year."}, "document_type": "contract"})
        )

        assert config.knowledge_documents.document_types == ["contract"]
        assert config.knowledge_documents.strict_types is True
        assert config.record_extraction.profile_columns == _CONTRACT_COLUMNS
        assert config.instructions_in("en") == "Contracts are filed by year."

    def test_picked_columns_replace_the_default_set_in_their_order(self):
        config = _loaded(_stored(instruction={"document_type": "invoice", "columns": ["Total amount", "Line item"]}))

        assert config.record_extraction.profile_columns == "Total amount, Line item"

    def test_blank_picked_columns_are_dropped_and_none_left_means_the_default_set(self):
        config = _loaded(_stored(instruction={"document_type": "contract", "columns": [" ", ""]}))

        assert config.record_extraction.profile_columns == _CONTRACT_COLUMNS

    def test_a_profile_stored_before_the_section_keeps_its_types_and_columns(self):
        config = _loaded(
            _stored(
                knowledge_documents={"document_types": ["contract", "invoice"]},
                record_extraction={"extraction_model_name": "text-generation/dummy", "columns": "a, b"},
            )
        )

        assert config.knowledge_documents.document_types == ["contract", "invoice"]
        assert config.knowledge_documents.strict_types is False
        assert config.record_extraction.profile_columns == "a, b"

    def test_old_stored_instructions_are_never_read_the_sections_default_prompt_is(self):
        config = _loaded(_stored(instructions={"en": "Old notes."}))

        assert config.instructions_in("en") == ProfileInstructionConfig().prompt.in_locale("en")
        assert "Old notes." not in (config.instructions_in("en") or "")

    def test_the_sections_prompt_applies_without_a_picked_type(self):
        config = _loaded(_stored(instruction={"prompt": {"en": "Contracts are filed by year."}}))

        assert config.instructions_in("en") == "Contracts are filed by year."
        assert config.knowledge_documents.strict_types is False

    def test_a_switched_off_section_gives_no_instructions(self):
        config = _loaded(_stored(instructions={"en": "Old notes."}, instruction=None))

        assert config.instructions_in("en") is None

    def test_an_empty_prompt_gives_no_instructions(self):
        config = _loaded(_stored(instruction={"prompt": {"en": ""}, "document_type": "contract"}))

        assert config.instructions_in("en") is None

    def test_a_switched_off_section_changes_nothing(self):
        config = _loaded(_stored(instruction=None))

        assert config.knowledge_documents.document_types == []
        assert config.knowledge_documents.strict_types is False
        assert config.record_extraction.profile_columns is None

    def test_a_type_the_catalog_no_longer_holds_is_not_applied(self):
        config = _loaded(_stored(instruction={"document_type": "retired_type"}))

        assert config.knowledge_documents.document_types == []
        assert config.knowledge_documents.strict_types is False


class TestStrictlyOneType:
    @pytest.mark.asyncio
    async def test_a_contracts_profile_reads_no_related_or_unclassified_document(self):
        strict = _config()
        strict.instruction = ProfileInstructionConfig(document_type="contract")
        config = KnowledgeExtractionAgentConfig.model_validate(strict.model_dump())

        _, contracts, _ = await _Run(config, DOCUMENTS).ask(
            "all contracts with Hooli", _reading([DocumentType.CONTRACT])
        )

        assert sorted(contracts) == [
            "finance/invoices/2025/hooli-contract-copy.pdf",
            "legal/contracts/hooli-framework.pdf",
        ]

    @pytest.mark.asyncio
    async def test_a_request_naming_no_type_still_reads_only_the_profiles(self):
        strict = _config()
        strict.instruction = ProfileInstructionConfig(document_type="invoice")
        config = KnowledgeExtractionAgentConfig.model_validate(strict.model_dump())

        _, invoices, _ = await _Run(config, DOCUMENTS).ask("everything from Hooli", _reading())

        assert sorted(invoices) == [
            "finance/invoices/2024/hooli-0.pdf",
            "finance/invoices/2025/hooli-1.pdf",
            "legal/contracts/hooli-invoice-filed-here.pdf",
        ]


class TestSemanticKeyword:
    def test_a_strict_single_type_supplies_the_kind_of_document(self):
        scope = KnowledgeDocumentRunScope(collections=[], restricting_types=[DocumentType.INVOICE], strict_types=True)

        assert WholeScopeRequest._profile_kind(scope) == (
            DocumentTypeCatalog.type_definition(DocumentType.INVOICE).description
        )

    @pytest.mark.parametrize(
        "scope",
        [
            KnowledgeDocumentRunScope(collections=[], restricting_types=[DocumentType.INVOICE]),
            KnowledgeDocumentRunScope(
                collections=[], restricting_types=[DocumentType.INVOICE, DocumentType.OFFER], strict_types=True
            ),
            KnowledgeDocumentRunScope(collections=[]),
        ],
        ids=["not-strict", "two-types", "no-type"],
    )
    def test_otherwise_the_request_words_stay(self, scope: KnowledgeDocumentRunScope):
        assert WholeScopeRequest._profile_kind(scope) is None
