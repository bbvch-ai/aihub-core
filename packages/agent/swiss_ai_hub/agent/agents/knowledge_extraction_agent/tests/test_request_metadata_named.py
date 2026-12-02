"""The reading keeps only the document types the user named and the conditions on whole documents (#2627 re-test):
"any document" read as contracts left out every invoice, and "lines from Hooli on the statements" read as a party
condition left out the statement whose lines name Hooli."""

from swiss_ai_hub.core.generative_ai import (
    DocumentAttribute,
    DocumentAttributeCondition,
    DocumentMetadataCounts,
    DocumentType,
)

from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_table import ExtractionTable
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

HOOLI = DocumentAttributeCondition(attribute=DocumentAttribute.PARTIES, contains="Hooli")
OVER_1000 = DocumentAttributeCondition(attribute=DocumentAttribute.TOTAL_AMOUNT, at_least="1'000", currency="EUR")


def _reading(
    types: list[DocumentType],
    conditions: list[DocumentAttributeCondition],
    document_condition: str | None = None,
    instructions: str | None = None,
) -> ExtractionRequestAnswer:
    return ExtractionRequestAnswer(
        is_table_request=True,
        confirms_sample=False,
        locations=[],
        fields="date, description, amount",
        document_condition=document_condition,
        document_types=types,
        attribute_conditions=conditions,
        instructions=instructions,
        calculation=None,
        document_kind=None,
        row_terms=None,
        document_terms=None,
    )


def test_a_type_the_request_never_names_is_dropped() -> None:
    reading = _reading([DocumentType.CONTRACT], [])

    named = reading.with_metadata_the_user_named("List every payment term or termination clause in any document.")

    assert named.document_types == []
    assert named.metadata_filter is None


def test_a_type_named_in_plural_or_another_language_stays() -> None:
    message = "Lines from Hooli on the statements; dazu alle Rechnungen"
    reading = _reading([DocumentType.ACCOUNT_STATEMENT, DocumentType.INVOICE], [])

    assert reading.with_metadata_the_user_named(message) is reading


def test_a_condition_stated_only_for_rows_is_dropped() -> None:
    reading = _reading([DocumentType.ACCOUNT_STATEMENT], [HOOLI], instructions="lines from Hooli")

    named = reading.with_metadata_the_user_named("Lines from Hooli on the statements: booking date, amount")

    assert named.attribute_conditions == []
    assert named.document_types == [DocumentType.ACCOUNT_STATEMENT]


def test_a_condition_on_the_document_stays_even_when_the_rows_repeat_it() -> None:
    reading = _reading(
        [DocumentType.INVOICE], [HOOLI], document_condition="invoices from Hooli", instructions="lines from Hooli"
    )

    assert reading.with_metadata_the_user_named("All invoice lines of invoices from Hooli") is reading


def test_an_amount_stated_only_for_rows_is_dropped() -> None:
    reading = _reading([DocumentType.INVOICE], [OVER_1000], instructions="only positions over EUR 1'000")

    named = reading.with_metadata_the_user_named("Invoice positions over EUR 1'000")

    assert named.attribute_conditions == []


def test_a_filter_set_aside_is_reported_as_such() -> None:
    t = AgentLocaleHandler("en")
    counts = DocumentMetadataCounts(excluded=16, excluded_examples=["a.pdf"], set_aside=True)

    lines = ExtractionTable.metadata_lines(counts, t)

    assert len(lines) == 1
    assert "16" in lines[0] and "a.pdf" not in lines[0]
