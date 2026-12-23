from datetime import UTC, date, datetime

import pytest

from swiss_ai_hub.core.generative_ai.document.classification.document_attribute import DocumentAttribute
from swiss_ai_hub.core.generative_ai.document.classification.document_type import DocumentType
from swiss_ai_hub.core.generative_ai.document.classification.document_type_catalog import DocumentTypeCatalog
from swiss_ai_hub.core.generative_ai.knowledge_documents.document_attribute_condition import (
    DocumentAttributeCondition,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.document_metadata_counts import DocumentMetadataCounts
from swiss_ai_hub.core.generative_ai.knowledge_documents.document_metadata_filter import DocumentMetadataFilter
from swiss_ai_hub.core.generative_ai.knowledge_documents.document_metadata_verdict import DocumentMetadataVerdict
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_listing import KnowledgeDocumentListing
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_summary import KnowledgeDocumentSummary
from swiss_ai_hub.core.generative_ai.knowledge_documents.path_date_range import PathDateRange
from swiss_ai_hub.core.generative_ai.retrievers.bucket_namespace_pair import BucketNamespacePair

pytestmark = pytest.mark.unit

MATCH, EXCLUDED, UNKNOWN = (
    DocumentMetadataVerdict.MATCH,
    DocumentMetadataVerdict.EXCLUDED,
    DocumentMetadataVerdict.UNKNOWN,
)


def _document(
    document_type: str | None,
    secondary: list[str] | None = None,
    path: str = "a.pdf",
    **attributes: str | float | list[str] | None,
) -> KnowledgeDocumentSummary:
    return KnowledgeDocumentSummary(
        id=path,
        collection=BucketNamespacePair(bucket_name="kb", namespace_name="finance"),
        path=path,
        filename=path,
        title=path,
        file_type="pdf",
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
        document_type=document_type,
        document_types=[document_type, *(secondary or [])] if document_type else [],
        document_attributes={f"document_{key}": value for key, value in attributes.items()},
    )


def _condition(attribute: DocumentAttribute, **values: str) -> DocumentAttributeCondition:
    readable = DocumentAttributeCondition(attribute=attribute, **values).readable()
    assert readable is not None
    return readable


def test_an_unclassified_document_is_unknown_and_kept() -> None:
    assert DocumentMetadataFilter(types=[DocumentType.CONTRACT]).verdict(_document(None)) is UNKNOWN


def test_a_type_matches_the_primary_or_a_secondary_type() -> None:
    contracts = DocumentMetadataFilter(types=[DocumentType.CONTRACT])

    assert contracts.verdict(_document("contract")) is MATCH
    assert contracts.verdict(_document("letter", secondary=["contract"])) is MATCH
    assert contracts.verdict(_document("invoice")) is EXCLUDED


@pytest.mark.parametrize("document_type", ["other", "memo"])
def test_other_and_a_type_the_catalog_no_longer_holds_are_unknown(document_type: str) -> None:
    hooli_contracts = DocumentMetadataFilter(
        types=[DocumentType.CONTRACT], conditions=[_condition(DocumentAttribute.PARTIES, contains="Hooli")]
    )

    assert hooli_contracts.verdict(_document(document_type)) is UNKNOWN


def test_an_attribute_only_a_secondary_type_carries_is_unknown() -> None:
    large_invoices = DocumentMetadataFilter(
        types=[DocumentType.INVOICE], conditions=[_condition(DocumentAttribute.TOTAL_AMOUNT, at_least="10000")]
    )

    assert large_invoices.verdict(_document("email_thread", secondary=["invoice"])) is UNKNOWN
    assert large_invoices.verdict(_document("report", secondary=["policy"])) is EXCLUDED


def test_text_matches_when_the_value_contains_it_case_ignored() -> None:
    hooli = DocumentMetadataFilter(conditions=[_condition(DocumentAttribute.PARTIES, contains="hooli")])

    assert hooli.verdict(_document("contract", parties=["Pied Piper Inc.", "Hooli AG"])) is MATCH
    assert hooli.verdict(_document("contract", parties=["Pied Piper Inc."])) is EXCLUDED
    assert hooli.verdict(_document("contract", parties=[])) is UNKNOWN
    assert hooli.verdict(_document("contract", parties=None)) is UNKNOWN


def test_an_attribute_the_type_does_not_carry_leaves_the_document_unknown() -> None:
    issued = DocumentMetadataFilter(conditions=[_condition(DocumentAttribute.TOTAL_AMOUNT, at_least="1000")])

    assert issued.verdict(_document("report")) is UNKNOWN
    assert issued.verdict(_document("invoice", total_amount=None)) is UNKNOWN


@pytest.mark.parametrize(
    ("wanted", "stored"),
    [
        (DocumentType.INVOICE, "credit_note"),
        (DocumentType.INVOICE, "offer"),
        (DocumentType.CREDIT_NOTE, "invoice"),
        (DocumentType.CONTRACT, "policy"),
        (DocumentType.CONTRACT, "service_level_agreement"),
    ],
)
def test_a_type_next_to_a_wanted_one_is_unknown(wanted: DocumentType, stored: str) -> None:
    assert DocumentMetadataFilter(types=[wanted]).verdict(_document(stored)) is UNKNOWN


def test_a_related_type_without_the_attribute_is_not_excluded_by_it() -> None:
    large_invoices = DocumentMetadataFilter(
        types=[DocumentType.INVOICE], conditions=[_condition(DocumentAttribute.TOTAL_AMOUNT, at_least="1000")]
    )

    assert large_invoices.verdict(_document("credit_note", total_amount=4000.0)) is UNKNOWN
    assert large_invoices.verdict(_document("letter", total_amount=4000.0)) is EXCLUDED


def test_text_that_only_resembles_the_wanted_one_is_unknown() -> None:
    hooli = DocumentMetadataFilter(conditions=[_condition(DocumentAttribute.PARTIES, contains="Hooli")])

    assert hooli.verdict(_document("invoice", parties=["Hooi AG", "Pied Piper GmbH"])) is UNKNOWN
    assert hooli.verdict(_document("invoice", parties=["Initech SA"])) is EXCLUDED


@pytest.mark.parametrize("stored", ["Switzerland", "Zürich", "Schweiz", "State of Nevada"])
def test_a_freely_worded_value_is_never_excluded_by_its_wording(stored: str) -> None:
    """A jurisdiction is written as the document words it, so "Swiss" against "Switzerland" says nothing either way;
    the judge reads the document condition in words."""
    swiss = DocumentMetadataFilter(conditions=[_condition(DocumentAttribute.JURISDICTION, contains="Swiss")])

    assert swiss.verdict(_document("contract", jurisdiction=stored)) is UNKNOWN
    assert swiss.verdict(_document("contract", jurisdiction="Swiss courts")) is MATCH


def test_only_descriptions_are_freely_worded_while_names_and_numbers_still_exclude() -> None:
    worded = {a for a in DocumentAttribute if DocumentTypeCatalog.attribute_definition(a).freely_worded}

    assert worded == {
        DocumentAttribute.JURISDICTION,
        DocumentAttribute.NOTICE_PERIOD,
        DocumentAttribute.SERVICE_LEVELS,
        DocumentAttribute.PRODUCT,
    }
    number = DocumentMetadataFilter(conditions=[_condition(DocumentAttribute.REFERENCE_NUMBER, contains="ACME-7")])
    assert number.verdict(_document("invoice", reference_number="INIT-2")) is EXCLUDED


def test_a_filter_that_leaves_out_every_document_is_set_aside() -> None:
    listing = KnowledgeDocumentListing.from_summaries(
        [_document("invoice", path="a.pdf", parties=["Initech SA"]), _document("letter", path="b.pdf")]
    )
    hooli_invoices = DocumentMetadataFilter(
        types=[DocumentType.INVOICE], conditions=[_condition(DocumentAttribute.PARTIES, contains="Hooli")]
    )

    kept, counts = listing.with_metadata(hooli_invoices)

    assert [document.path for document in kept.documents] == ["a.pdf", "b.pdf"]
    assert counts.set_aside and counts.excluded == 2


def test_a_filter_that_keeps_one_document_is_applied() -> None:
    listing = KnowledgeDocumentListing.from_summaries(
        [_document("invoice", path="a.pdf"), _document("letter", path="b.pdf")]
    )

    kept, counts = listing.with_metadata(DocumentMetadataFilter(types=[DocumentType.INVOICE]))

    assert [document.path for document in kept.documents] == ["a.pdf"]
    assert not counts.set_aside


def test_a_condition_knows_whether_a_text_states_its_value() -> None:
    hooli = _condition(DocumentAttribute.PARTIES, contains="Hooli")
    over_1000 = _condition(DocumentAttribute.TOTAL_AMOUNT, at_least="1000")

    assert hooli.stated_in("lines from Hooli AG")
    assert not hooli.stated_in("lines from Initech")
    assert not hooli.stated_in(None)
    assert over_1000.stated_in("positions over 1'000 EUR")
    assert not over_1000.stated_in("positions over 100 EUR")


@pytest.mark.parametrize(
    ("document_type", "message", "named"),
    [
        (DocumentType.INVOICE, "List every invoice", True),
        (DocumentType.INVOICE, "Alle Rechnungen von 2025", True),
        (DocumentType.ACCOUNT_STATEMENT, "Lines from Hooli on the statements", True),
        (DocumentType.CREDIT_NOTE, "Only credit notes, please", True),
        (DocumentType.CONTRACT, "List every payment term or termination clause in any document", False),
        (DocumentType.OFFER, "Nur Angebote: Angebotsnummer, Betrag", True),
    ],
)
def test_the_catalog_knows_whether_a_message_names_a_type(
    document_type: DocumentType, message: str, named: bool
) -> None:
    assert DocumentTypeCatalog.named_in(document_type, message) is named


def test_text_alternatives_and_punctuation() -> None:
    numbers = DocumentMetadataFilter(
        conditions=[_condition(DocumentAttribute.REFERENCE_NUMBER, contains="ACME-2025-001|ACME-2025-003")]
    )

    assert numbers.verdict(_document("invoice", reference_number="ACME-2025-003")) is MATCH
    assert numbers.verdict(_document("invoice", reference_number="acme 2025 001")) is MATCH
    assert numbers.verdict(_document("invoice", reference_number="INV-7731")) is EXCLUDED


def test_amounts_match_a_range() -> None:
    large = DocumentMetadataFilter(conditions=[_condition(DocumentAttribute.TOTAL_AMOUNT, at_least="1'000")])

    assert large.verdict(_document("invoice", total_amount=4860.35)) is MATCH
    assert large.verdict(_document("invoice", total_amount=999.0)) is EXCLUDED


def test_an_amount_in_another_or_no_recorded_currency_is_unknown() -> None:
    condition = _condition(DocumentAttribute.TOTAL_AMOUNT, at_least="CHF 10'000")
    large = DocumentMetadataFilter(conditions=[condition])

    assert condition.currency == "CHF"
    assert large.verdict(_document("invoice", total_amount=12_000.0, currency="CHF")) is MATCH
    assert large.verdict(_document("invoice", total_amount=9_000.0, currency="CHF")) is EXCLUDED
    assert large.verdict(_document("invoice", total_amount=9_800.0, currency="EUR")) is UNKNOWN
    assert large.verdict(_document("invoice", total_amount=500_000.0, currency="JPY")) is UNKNOWN
    assert large.verdict(_document("invoice", total_amount=12_000.0)) is UNKNOWN


def test_a_currency_the_parser_cannot_read_drops_the_amount_condition() -> None:
    named = DocumentAttributeCondition(attribute=DocumentAttribute.TOTAL_AMOUNT, at_least="10000", currency="Franken")
    unreadable = DocumentAttributeCondition(attribute=DocumentAttribute.TOTAL_AMOUNT, at_least="10000", currency="bits")

    assert (readable := named.readable()) is not None and readable.currency == "CHF"
    assert unreadable.readable() is None


def test_a_stored_date_covers_its_whole_precision() -> None:
    march = DocumentMetadataFilter(
        conditions=[_condition(DocumentAttribute.DATE, at_least="2025-03-10", at_most="2025-03-20")]
    )

    assert march.verdict(_document("invoice", date="2025-03-01", date_precision="month")) is MATCH
    assert march.verdict(_document("invoice", date="2025-03-01", date_precision="day")) is EXCLUDED
    assert march.verdict(_document("invoice", date="2025-01-01", date_precision="year")) is MATCH
    assert march.verdict(_document("invoice", date=None)) is UNKNOWN


def test_a_period_attribute_overlapping_the_range_matches() -> None:
    running_in_2025 = DocumentMetadataFilter(
        conditions=[_condition(DocumentAttribute.PERIOD, at_least="2025-01-01", at_most="2025-12-31")]
    )

    assert running_in_2025.verdict(_document("contract", period_start="2024-06-01", period_end="2026-05-31")) is MATCH
    assert (
        running_in_2025.verdict(_document("contract", period_start="2023-01-01", period_end="2023-12-31")) is EXCLUDED
    )
    assert running_in_2025.verdict(_document("contract", period_start="2025-04-01")) is MATCH


@pytest.mark.parametrize(
    ("stored", "verdict"),
    [
        ({"period_start": "2024-06-01"}, UNKNOWN),
        ({"period_start": "2025-04-01"}, MATCH),
        ({"period_start": "2026-02-01"}, EXCLUDED),
        ({"period_end": "2026-03-31"}, UNKNOWN),
        ({"period_end": "2025-09-30"}, MATCH),
        ({"period_end": "2024-12-31"}, EXCLUDED),
        ({}, UNKNOWN),
    ],
)
def test_a_period_with_one_end_is_excluded_only_when_that_end_puts_it_outside(
    stored: dict[str, str], verdict: DocumentMetadataVerdict
) -> None:
    running_in_2025 = DocumentMetadataFilter(
        conditions=[_condition(DocumentAttribute.PERIOD, at_least="2025-01-01", at_most="2025-12-31")]
    )

    assert running_in_2025.verdict(_document("contract", **stored)) is verdict


def test_a_period_with_one_end_against_an_open_range() -> None:
    from_2025 = DocumentMetadataFilter(conditions=[_condition(DocumentAttribute.PERIOD, at_least="2025-01-01")])

    assert from_2025.verdict(_document("contract", period_start="2024-06-01")) is UNKNOWN
    assert from_2025.verdict(_document("contract", period_end="2024-06-30")) is EXCLUDED
    assert from_2025.verdict(_document("contract", period_end="2025-06-30")) is MATCH


def test_the_request_period_applies_to_the_document_date() -> None:
    offers = DocumentMetadataFilter(types=[DocumentType.OFFER])
    year_2025 = PathDateRange(start=date(2025, 1, 1), end=date(2025, 12, 31))

    assert offers.verdict(_document("offer", date="2025-05-02", date_precision="day"), year_2025) is MATCH
    assert offers.verdict(_document("offer", date="2024-05-02", date_precision="day"), year_2025) is EXCLUDED
    assert offers.verdict(_document("offer", date=None), year_2025) is UNKNOWN


def test_one_exclusion_wins_over_an_unknown_part() -> None:
    hooli_contracts = DocumentMetadataFilter(
        types=[DocumentType.CONTRACT], conditions=[_condition(DocumentAttribute.PARTIES, contains="Hooli")]
    )

    assert hooli_contracts.verdict(_document("invoice", parties=None)) is EXCLUDED


@pytest.mark.parametrize(
    ("condition", "readable"),
    [
        (DocumentAttributeCondition(attribute=DocumentAttribute.ISSUER), False),
        (DocumentAttributeCondition(attribute=DocumentAttribute.ISSUER, contains="  "), False),
        (DocumentAttributeCondition(attribute=DocumentAttribute.DATE, contains="2025"), False),
        (DocumentAttributeCondition(attribute=DocumentAttribute.DATE, at_least="soon"), False),
        (DocumentAttributeCondition(attribute=DocumentAttribute.TOTAL_AMOUNT, at_least="5", at_most="1"), False),
        (DocumentAttributeCondition(attribute=DocumentAttribute.DATE, at_least="2025"), True),
        (DocumentAttributeCondition(attribute=DocumentAttribute.ISSUER, contains="Hooli"), True),
    ],
)
def test_a_condition_code_cannot_compare_is_dropped(condition: DocumentAttributeCondition, readable: bool) -> None:
    assert (condition.readable() is not None) is readable


def test_a_filter_of_nothing_readable_is_none() -> None:
    unreadable = DocumentAttributeCondition(attribute=DocumentAttribute.DATE, at_least="soon")

    assert DocumentMetadataFilter.of([], [unreadable]) is None
    assert DocumentMetadataFilter.of([DocumentType.INVOICE], [unreadable]) == DocumentMetadataFilter(
        types=[DocumentType.INVOICE]
    )


def test_counts_bound_their_examples() -> None:
    outcomes = [(f"folder/{index:03}.pdf", EXCLUDED) for index in range(30)] + [("kept.pdf", UNKNOWN)]

    counts = DocumentMetadataCounts.collect(outcomes)

    assert (counts.matched, counts.excluded, counts.unknown) == (0, 30, 1)
    assert len(counts.excluded_examples) == DocumentMetadataCounts.EXCLUDED_EXAMPLE_LIMIT


class TestStrictTypes:
    """A profile with exactly one type reads only documents classified as it (#573, step 7)."""

    STRICT = DocumentMetadataFilter(types=[DocumentType.CONTRACT], strict=True)

    def test_a_document_of_the_type_matches(self) -> None:
        assert self.STRICT.verdict(_document("contract")) is MATCH
        assert self.STRICT.verdict(_document("report", secondary=["contract"])) is MATCH

    @pytest.mark.parametrize("document_type", [None, "other", "no_longer_a_type"])
    def test_an_unclassified_document_is_excluded(self, document_type: str | None) -> None:
        assert self.STRICT.verdict(_document(document_type)) is EXCLUDED

    def test_a_related_type_is_excluded_rather_than_judged(self) -> None:
        assert self.STRICT.verdict(_document("service_level_agreement")) is EXCLUDED
        assert not self.STRICT.allows_type(DocumentType.SERVICE_LEVEL_AGREEMENT)
        assert self.STRICT.allows_type(DocumentType.CONTRACT)

    def test_without_strict_the_related_and_unclassified_stay_unknown(self) -> None:
        relaxed = DocumentMetadataFilter(types=[DocumentType.CONTRACT])
        assert relaxed.verdict(_document("service_level_agreement")) is UNKNOWN
        assert relaxed.verdict(_document(None)) is UNKNOWN

    def test_strict_without_types_excludes_nothing(self) -> None:
        conditions_only = DocumentMetadataFilter(
            conditions=[_condition(DocumentAttribute.PARTIES, contains="Hooli")], strict=True
        )
        assert conditions_only.verdict(_document(None)) is UNKNOWN

    def test_the_listing_keeps_only_the_type(self) -> None:
        listing = KnowledgeDocumentListing.from_summaries(
            [_document("contract", path="c.pdf"), _document("service_level_agreement", path="s.pdf"), _document(None)]
        )
        assert [d.path for d in listing.of_types([DocumentType.CONTRACT], strict=True).documents] == ["c.pdf"]
        assert len(listing.of_types([DocumentType.CONTRACT]).documents) == 3
