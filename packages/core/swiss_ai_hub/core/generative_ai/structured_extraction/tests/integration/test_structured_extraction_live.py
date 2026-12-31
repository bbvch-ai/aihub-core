"""Structured extraction against real models through the dev stack's LiteLLM gateway.

`STRUCTURED_EXTRACTION_TEST_MODEL` picks the model for the acceptance tests (default gemma-4-31B-it).
`STRUCTURED_EXTRACTION_CONSISTENCY_MODELS`, a comma-separated list, opts into the schema consistency report; run it with
`-s` to see the table. It measures rather than asserts, because which model is consistent enough is a team decision.
"""

import asyncio
import os
from collections import Counter
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from llama_index.llms.openai_like import OpenAILike

from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document import KnowledgeDocument
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_summary import KnowledgeDocumentSummary
from swiss_ai_hub.core.generative_ai.resources.costs.llm_cost_tracker import LLMCostTracker
from swiss_ai_hub.core.generative_ai.resources.models.llm.llm_config import LLMConfig
from swiss_ai_hub.core.generative_ai.retrievers.bucket_namespace_pair import BucketNamespacePair
from swiss_ai_hub.core.generative_ai.structured_extraction.document_match import DocumentMatch
from swiss_ai_hub.core.generative_ai.structured_extraction.record_extractor import RecordExtractor
from swiss_ai_hub.core.generative_ai.structured_extraction.record_field import RecordField
from swiss_ai_hub.core.generative_ai.structured_extraction.record_schema import RecordSchema
from swiss_ai_hub.core.generative_ai.structured_extraction.record_schema_builder import RecordSchemaBuilder
from swiss_ai_hub.core.generative_ai.structured_extraction.vat_rate_check import VatRateCheck
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler

pytestmark = [pytest.mark.integration, pytest.mark.external]

_MODEL = os.environ.get("STRUCTURED_EXTRACTION_TEST_MODEL", "text-generation/gemma-4-31B-it")
_CONSISTENCY_MODELS = [m for m in os.environ.get("STRUCTURED_EXTRACTION_CONSISTENCY_MODELS", "").split(",") if m]
_CONSISTENCY_RUNS = 5
_INVOICE_DESCRIPTION = "invoice number, date, supplier, line description, amount, currency"

_INVOICE = """# Invoice INV-2025-0412

Supplier: Helvetic IT Supplies AG, Bahnhofstrasse 10, 8001 Zürich
Date: 2025-03-14
Customer: Acme Engineering GmbH

| Pos | Description | Amount | Currency |
|-----|-------------|--------|----------|
| 1 | Laptop Lenovo ThinkPad T14 | 1450.00 | CHF |
| 2 | Docking station USB-C | 289.00 | CHF |
| 3 | Monitor Dell U2723QE 27" | 612.50 | CHF |
| 4 | Microsoft 365 Business licence, 12 months | 264.00 | CHF |
| 5 | Mechanical keyboard | 129.90 | CHF |
| 6 | Antivirus subscription renewal | 59.00 | CHF |
| 7 | External SSD 2 TB | 189.00 | CHF |

Total: 2993.40 CHF. Payable within 30 days.
"""

_INVOICE_WITH_TAX = """# Rechnung 04916522

Helvetic IT Supplies AG, Bahnhofstrasse 10, 8001 Zürich
Datum: 03.12.2026
Leistungen November 2026

| Datum | Beschreibung | Stunden | Ansatz | Betrag CHF |
|-------|--------------|---------|--------|------------|
| | Dienstleistungen IT Allgemeinheit | | | 1380.00 |
| 16.11.2026 | Firewall Regeln angepasst | 2.00 | 184.00 | 368.00 |
| 18.11.2026 | Backup geprüft | 1.50 | 184.00 | 276.00 |
| 23.11.2026 | Server aktualisiert | 4.00 | 184.00 | 736.00 |
| | Dienstleistungen Standort VN | | | 625.85 |
| 30.11.2026 | Monitoring Pauschale | 1.00 | 625.85 | 625.85 |

| Total exkl. MWST | 2005.85 |
| MWST 8.1 % | 162.45 |
| Rechnungsbetrag | 2168.30 |
"""

_LINE_SCHEMA = RecordSchema(
    fields=[
        RecordField(name="position", type="integer", description="Position number of the invoice line"),
        RecordField(name="description", type="string", description="What the line bills for"),
        RecordField(name="amount", type="number", description="Billed amount of the line in CHF"),
    ]
)


def _windows_at_once() -> asyncio.Semaphore:
    """As the agents call the extractor: windows side by side, bounded."""
    return asyncio.Semaphore(4)


def _document(text: str, title: str = "Invoice INV-2025-0412") -> KnowledgeDocument:
    summary = KnowledgeDocumentSummary(
        id="live-doc",
        collection=BucketNamespacePair(bucket_name="kb", namespace_name="finance"),
        collection_name="kb/finance",
        path="invoices/2025/helvetic.pdf",
        filename="helvetic.pdf",
        title=title,
        file_type="pdf",
        updated_at=datetime(2025, 3, 14, tzinfo=UTC),
    )
    return KnowledgeDocument(summary=summary, text=text, text_length=len(text), start=0, end=len(text))


def _long_contract() -> str:
    """Thirty pages of terms with six billed lines spread through it, the last on the final page."""
    filler = (
        "The contractor shall perform the services with the care of a diligent professional, keep all information "
        "received confidential, and inform the client without delay of any circumstance that may endanger the "
        "timely completion of the work. Clause {n} applies in addition to the general terms and conditions."
    )
    lines = {
        1: "Position 1: Rack server Dell PowerEdge R760, 8900.00 CHF.",
        80: "Position 2: Network switch Cisco C9300, 4200.00 CHF.",
        160: "Position 3: UPS APC Smart-UPS 3000, 1850.00 CHF.",
        240: "Position 4: Firewall appliance FortiGate 100F, 3100.00 CHF.",
        320: "Position 5: Backup NAS Synology RS3621, 5400.00 CHF.",
        399: "Position 6: Rack cabinet 42U with cabling, 1290.00 CHF.",
    }
    return "\n\n".join(lines.get(n, filler.format(n=n)) for n in range(400))


def _contract_header(supplier: str) -> str:
    return f"# Contract HW-2025-117\n\nSupplier: {supplier}\nClient: Acme Engineering GmbH\n\n"


def _llm() -> tuple[LLMConfig, OpenAILike, LLMCostTracker]:
    llm_config = LLMConfig(model_name=_MODEL)
    llm, cost_tracker = llm_config.to_llama_index()
    return llm_config, llm, cost_tracker


@pytest.mark.asyncio
async def test_invoice_description_yields_a_schema_with_those_fields() -> None:
    _, llm, _ = _llm()

    schema = await RecordSchemaBuilder.build(_INVOICE_DESCRIPTION, llm, LocaleHandler("en"))

    names = " ".join(schema.field_names)
    assert len(schema.fields) == 6
    assert all(concept in names for concept in ("invoice", "date", "supplier", "description", "amount", "currency"))


@pytest.mark.asyncio
async def test_five_hardware_lines_yield_five_records_and_are_costed() -> None:
    llm_config, llm, cost_tracker = _llm()

    result = await RecordExtractor.extract(
        _LINE_SCHEMA,
        _document(_INVOICE),
        llm,
        llm_config,
        LocaleHandler("en"),
        instructions="Only hardware positions. Software licences and subscriptions are not hardware.",
    )

    assert not result.failed, result.failure_reason
    assert sorted(record.values["position"] for record in result.records) == [1, 2, 3, 5, 7]
    assert {record.provenance.filename for record in result.records} == {"helvetic.pdf"}
    assert cost_tracker.get_total_costs().prompt_token_count > 0


@pytest.mark.asyncio
async def test_document_without_matching_content_yields_zero_records() -> None:
    llm_config, llm, _ = _llm()
    minutes = "Team meeting minutes, 3 March 2025. Discussed the summer party and the new coffee machine rota."

    result = await RecordExtractor.extract(_LINE_SCHEMA, _document(minutes), llm, llm_config, LocaleHandler("en"))

    assert not result.failed, result.failure_reason
    assert result.records == []


@pytest.mark.slow
@pytest.mark.asyncio
async def test_long_document_is_extracted_completely_without_duplicates() -> None:
    llm_config, llm, _ = _llm()

    result = await RecordExtractor.extract(
        _LINE_SCHEMA,
        _document(_long_contract(), title="Hardware contract"),
        llm,
        llm_config,
        LocaleHandler("en"),
        limiter=_windows_at_once(),
    )

    assert not result.failed, result.failure_reason
    assert result.window_count > 1
    assert [record.values["position"] for record in result.records] == [1, 2, 3, 4, 5, 6]


@pytest.mark.slow
@pytest.mark.asyncio
async def test_values_stated_once_in_the_header_reach_records_on_later_pages() -> None:
    llm_config, llm, _ = _llm()
    header = "# Contract HW-2025-117\n\nSupplier: Helvetic IT Supplies AG\nClient: Acme Engineering GmbH\n\n"
    schema = RecordSchema(
        fields=[
            RecordField(name="contract_number", type="string", description="Number of the contract, e.g. HW-2024-1"),
            RecordField(name="supplier", type="string", description="Company that supplies the positions"),
            *_LINE_SCHEMA.fields,
        ]
    )

    result = await RecordExtractor.extract(
        schema,
        _document(header + _long_contract(), title="Hardware contract"),
        llm,
        llm_config,
        LocaleHandler("en"),
        limiter=_windows_at_once(),
    )

    assert not result.failed, result.failure_reason
    assert result.window_count > 1
    assert [record.values["position"] for record in result.records] == [1, 2, 3, 4, 5, 6]
    assert {record.values["contract_number"] for record in result.records} == {"HW-2025-117"}
    assert {record.values["supplier"] for record in result.records} == {"Helvetic IT Supplies AG"}


@pytest.mark.slow
@pytest.mark.flaky
@pytest.mark.asyncio
async def test_long_markdown_table_is_extracted_once_per_row_with_exact_amounts() -> None:
    """A table row is one line, so a window edge inside it would hand the model a truncated amount.

    Flaky because the 300 rows come back as about 9,000 output tokens: under CI's 300 s timeout only while the provider
    generates faster than about 30 tokens/s, and it measured 21 on 2026-10-12 (421 s).
    """
    llm_config, llm, _ = _llm()
    amounts = {n: float(f"{50 + n * 7}.50") for n in range(1, 301)}
    rows = "\n".join(f"| {n} | External SSD 2 TB | {amount:.2f} | CHF |" for n, amount in amounts.items())
    table = f"# Invoice INV-2025-0977\n\n| Pos | Description | Amount | Currency |\n|---|---|---|---|\n{rows}\n"

    result = await RecordExtractor.extract(
        _LINE_SCHEMA,
        _document(table, title="Invoice INV-2025-0977"),
        llm,
        llm_config,
        LocaleHandler("en"),
        limiter=_windows_at_once(),
    )

    assert not result.failed, result.failure_reason
    assert result.window_count > 1
    assert {record.values["position"]: record.values["amount"] for record in result.records} == amounts
    assert len(result.records) == len(amounts)


@pytest.mark.asyncio
async def test_an_invoice_from_another_supplier_is_skipped_with_its_reason() -> None:
    llm_config, llm, _ = _llm()

    result = await RecordExtractor.extract(
        _LINE_SCHEMA,
        _document(_INVOICE),
        llm,
        llm_config,
        LocaleHandler("en"),
        document_condition="only invoices from Hooli",
    )

    assert result.skipped, result.document_match
    assert result.records == []
    assert "Helvetic" in result.document_match.reason


@pytest.mark.asyncio
async def test_an_invoice_from_the_named_supplier_is_extracted() -> None:
    llm_config, llm, _ = _llm()

    result = await RecordExtractor.extract(
        _LINE_SCHEMA,
        _document(_INVOICE),
        llm,
        llm_config,
        LocaleHandler("en"),
        document_condition="only invoices from Helvetic IT Supplies",
    )

    assert not result.skipped, result.document_match
    assert sorted(record.values["position"] for record in result.records) == [1, 2, 3, 4, 5, 6, 7]


@pytest.mark.asyncio
async def test_a_qualifying_invoice_still_keeps_only_the_rows_the_instructions_ask_for() -> None:
    """The judged window must not read "as if there were no document condition" as "keep every row"."""
    llm_config, llm, _ = _llm()

    result = await RecordExtractor.extract(
        _LINE_SCHEMA,
        _document(_INVOICE),
        llm,
        llm_config,
        LocaleHandler("en"),
        instructions="Only hardware positions. Software licences and subscriptions are not hardware.",
        document_condition="only invoices from Helvetic IT Supplies",
    )

    assert result.document_match.verdict == "yes", result.document_match
    assert sorted(record.values["position"] for record in result.records) == [1, 2, 3, 5, 7]


@pytest.mark.asyncio
async def test_an_invoice_without_a_supplier_line_in_its_opening_is_unsure() -> None:
    """An absent fact is not a contradiction, so the document is read and its rows are checked by a person."""
    llm_config, llm, _ = _llm()
    invoice = _INVOICE.replace("Supplier: Helvetic IT Supplies AG, Bahnhofstrasse 10, 8001 Zürich\n", "")

    result = await RecordExtractor.extract(
        _LINE_SCHEMA,
        _document(invoice),
        llm,
        llm_config,
        LocaleHandler("en"),
        document_condition="only invoices from Hooli",
    )

    assert result.document_match.verdict == "unsure", result.document_match
    assert sorted(record.values["position"] for record in result.records) == [1, 2, 3, 4, 5, 6, 7]


@pytest.mark.asyncio
async def test_an_invoice_that_writes_no_currency_is_unsure_under_a_currency_condition() -> None:
    """A currency guessed from the supplier's country is not stated, so it never fails the document."""
    llm_config, llm, _ = _llm()
    invoice = (
        _INVOICE.replace(" | Currency |", " |")
        .replace("|----------|", "|")
        .replace(" | CHF |", " |")
        .replace(" CHF.", ".")
    )

    result = await RecordExtractor.extract(
        _LINE_SCHEMA,
        _document(invoice),
        llm,
        llm_config,
        LocaleHandler("en"),
        document_condition="only invoices in GBP",
    )

    assert "CHF" not in invoice
    assert result.document_match.verdict == "unsure", result.document_match


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_long_contract_failing_the_condition_is_read_in_one_call() -> None:
    llm_config, llm, _ = _llm()
    predict = type(llm).astructured_predict

    with patch.object(type(llm), "astructured_predict", autospec=True, side_effect=predict) as calls:
        result = await RecordExtractor.extract(
            _LINE_SCHEMA,
            _document(_contract_header("Initech AG") + _long_contract(), title="Hardware contract"),
            llm,
            llm_config,
            LocaleHandler("en"),
            limiter=_windows_at_once(),
            document_condition="only contracts with Hooli",
        )

    assert result.window_count > 1
    assert result.skipped, result.document_match
    assert calls.await_count == 1


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_long_contract_signed_on_its_last_page_is_unsure_not_skipped() -> None:
    llm_config, llm, _ = _llm()
    signature = "\n\nSigned for the client: Anna Muster, Zürich, 2025-03-20. Signed for the supplier: Beat Keller."
    text = _contract_header("Helvetic IT Supplies AG") + _long_contract() + signature

    result = await RecordExtractor.extract(
        _LINE_SCHEMA,
        _document(text, title="Hardware contract"),
        llm,
        llm_config,
        LocaleHandler("en"),
        limiter=_windows_at_once(),
        document_condition="only signed versions",
    )

    assert result.window_count > 1
    assert result.document_match.verdict == "unsure", result.document_match
    assert [record.values["position"] for record in result.records] == [1, 2, 3, 4, 5, 6]


def _invoice(header: str) -> str:
    """`_INVOICE`'s lines under another header."""
    return header + _INVOICE[_INVOICE.index("| Pos |") :]


async def _judged(text: str, condition: str, locale: str = "en", title: str = "Invoice") -> DocumentMatch | None:
    llm_config, llm, _ = _llm()
    result = await RecordExtractor.extract(
        _LINE_SCHEMA, _document(text, title=title), llm, llm_config, LocaleHandler(locale), document_condition=condition
    )
    return result.document_match


@pytest.mark.asyncio
async def test_a_supplier_named_without_a_label_that_differs_is_no() -> None:
    text = _invoice("Umbra Logistik AG\nMusterweg 3, 4051 Basel\n\n# Invoice 2025-311\n\nDate: 2025-03-14\n\n")

    match = await _judged(text, "only invoices from Hooli AG")

    assert match.verdict == "no", match


@pytest.mark.asyncio
async def test_a_name_that_merely_contains_the_requested_name_is_another_party() -> None:
    text = _invoice("# Invoice 2025-312\n\nSupplier: Rosenberg AG, Seestrasse 4, 8002 Zürich\nDate: 2025-03-14\n\n")

    match = await _judged(text, "only invoices from Berg AG")

    assert match.verdict == "no", match


_OCR_HEADER = "# Invoice 2025-313\n\nSupplier: Vantra AG, Industriestrasse 21, 6300 Zug\nDate: 2025-03-14\n\n"


@pytest.mark.asyncio
async def test_a_misread_supplier_name_with_the_right_name_elsewhere_is_not_skipped() -> None:
    """The header lost a letter to OCR; the payment details still name the supplier (demo dry run, "Hooi AG").

    "yes" and "unsure" both keep the document; the model may read the payee as a variant of the header name.
    """
    text = _invoice(_OCR_HEADER) + "\nPlease transfer the amount to Vantora AG, IBAN CH93 0076 2011 6238 5295 7.\n"

    match = await _judged(text, "only invoices from Vantora AG")

    assert match.verdict in ("yes", "unsure"), match


_OTHER_SUPPLIER_HEADER = (
    "# Invoice 2025-314\n\nSupplier: Kestrel Mietwagen GmbH, Bahnhofstrasse 4, 8001 Zürich\nDate: 2025-03-14\n\n"
)


@pytest.mark.asyncio
async def test_a_requested_name_only_inside_a_web_address_does_not_meet_the_condition() -> None:
    """The real-invoice e2e kept a rental invoice whose note links to the requested supplier's website."""
    text = _invoice(_OTHER_SUPPLIER_HEADER) + "\nNote: more information at www.vantora.ch\n"

    match = await _judged(text, "only invoices from Vantora AG")

    assert match.verdict == "no", match


@pytest.mark.asyncio
async def test_a_supplier_name_a_letter_off_and_nowhere_else_is_unsure() -> None:
    match = await _judged(_invoice(_OCR_HEADER), "only invoices from Vantora AG")

    assert match.verdict == "unsure", match


@pytest.mark.asyncio
async def test_a_plain_invoice_does_not_meet_a_credit_note_condition() -> None:
    match = await _judged(_INVOICE, "only credit notes", title="Invoice INV-2025-0412")

    assert match.verdict == "no", match


@pytest.mark.asyncio
async def test_a_date_outside_the_quarter_is_no() -> None:
    match = await _judged(_INVOICE, "only invoices dated in Q2 2025", title="Invoice INV-2025-0412")

    assert match.verdict == "no", match


@pytest.mark.asyncio
async def test_a_german_condition_on_a_german_invoice_from_another_supplier_is_no() -> None:
    text = _invoice(
        "# Rechnung RE-2025-118\n\nLieferant: Alpenblick Bürobedarf AG, Hauptgasse 9, 3011 Bern\nDatum: 14.03.2025\n\n"
    )

    match = await _judged(text, "nur Rechnungen von Hooli AG", locale="de", title="Rechnung RE-2025-118")

    assert match.verdict == "no", match


@pytest.mark.asyncio
async def test_a_french_condition_on_a_french_invoice_from_another_supplier_is_no() -> None:
    text = _invoice(
        "# Facture F-2025-77\n\nFournisseur : Papeterie du Lac SA, Rue du Rhône 12, 1204 Genève\nDate : 14.03.2025\n\n"
    )

    match = await _judged(text, "seulement les factures de Hooli SA", locale="fr", title="Facture F-2025-77")

    assert match.verdict == "no", match


@pytest.mark.asyncio
async def test_a_date_only_condition_keeps_a_credit_note_dated_inside_the_period() -> None:
    """A condition that names no document type never fails a document for its type (regression of e2e D06b)."""
    text = _invoice(
        "# Credit Note CN-2025-031\n\nSupplier: Helvetic IT Supplies AG, Bahnhofstrasse 10, 8001 Zürich\n"
        "Date: 2025-03-14\nRefers to invoice INV-2025-0412\n\n"
    )

    match = await _judged(text, "dated between 1 January 2025 and 31 March 2025", title="Credit Note CN-2025-031")

    assert match.verdict == "yes", match


@pytest.mark.asyncio
async def test_a_german_date_only_condition_keeps_a_gutschrift_dated_inside_the_period() -> None:
    text = _invoice(
        "# Gutschrift GS-2025-031\n\nLieferant: Alpenblick Bürobedarf AG, Hauptgasse 9, 3011 Bern\n"
        "Datum: 14.03.2025\nZu Rechnung RE-2025-118\n\n"
    )

    match = await _judged(
        text, "datiert zwischen dem 1. Januar 2025 und dem 31. März 2025", locale="de", title="Gutschrift GS-2025-031"
    )

    assert match.verdict == "yes", match


_DRAFT_SPEC = """# Payment Service Specification

Document status: DRAFT
Author: Platform Engineering department
Version: 0.3

## Requirements

REQ-1: The service shall confirm every payment within two seconds.
REQ-2: The service shall keep an audit log of every refund for ten years.
REQ-3: The service shall reject payments above CHF 50,000 without a second approval.
"""
_REQUIREMENT_SCHEMA = RecordSchema(
    fields=[
        RecordField(name="requirement_id", type="string", description="Identifier of the requirement, e.g. REQ-1"),
        RecordField(name="text", type="string", description="What the requirement demands"),
    ]
)


async def _judged_spec(condition: str) -> DocumentMatch | None:
    llm_config, llm, _ = _llm()
    result = await RecordExtractor.extract(
        _REQUIREMENT_SCHEMA,
        _document(_DRAFT_SPEC, title="Payment Service Specification"),
        llm,
        llm_config,
        LocaleHandler("en"),
        document_condition=condition,
    )
    return result.document_match


@pytest.mark.asyncio
async def test_a_draft_meets_a_condition_that_asks_for_no_status() -> None:
    """Drafts are routine for specifications and policies; only a condition on status may fail them (review M1)."""
    match = await _judged_spec("documents written by the Platform Engineering department")

    assert match.verdict == "yes", match


@pytest.mark.asyncio
async def test_a_draft_fails_a_condition_that_asks_for_approved_documents() -> None:
    match = await _judged_spec("only approved, final documents")

    assert match.verdict == "no", match


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_long_contract_naming_its_supplier_only_after_the_first_window_is_unsure() -> None:
    """The sharpened "no" must stay limited to a stated value: a supplier that window 0 does not show is unsure."""
    llm_config, llm, _ = _llm()
    header = "# Contract HW-2025-117\n\nClient: Acme Engineering GmbH\n\n"
    supplier = "\n\nThe supplier under this contract is Hooli AG, Bahnhofplatz 1, 8001 Zürich."

    result = await RecordExtractor.extract(
        _LINE_SCHEMA,
        _document(header + _long_contract() + supplier, title="Hardware contract"),
        llm,
        llm_config,
        LocaleHandler("en"),
        limiter=_windows_at_once(),
        document_condition="only contracts whose supplier is Hooli AG",
    )

    assert result.window_count > 1
    assert result.document_match.verdict == "unsure", result.document_match
    assert [record.values["position"] for record in result.records] == [1, 2, 3, 4, 5, 6]


@pytest.mark.skipif(not _CONSISTENCY_MODELS, reason="set STRUCTURED_EXTRACTION_CONSISTENCY_MODELS to measure")
@pytest.mark.asyncio
@pytest.mark.parametrize("model_name", _CONSISTENCY_MODELS)
async def test_schema_consistency_report(model_name: str) -> None:
    llm, _ = LLMConfig(model_name=model_name).to_llama_index()
    outcomes: Counter[str] = Counter()
    for _ in range(_CONSISTENCY_RUNS):
        try:
            schema = await RecordSchemaBuilder.build(_INVOICE_DESCRIPTION, llm, LocaleHandler("en"))
            outcomes[", ".join(f"{f.name}:{f.type}" for f in schema.fields)] += 1
        except ValueError as unusable:
            outcomes[f"FAILED {type(unusable).__name__}"] += 1

    print(f"\n{model_name}: {outcomes.most_common(1)[0][1]}/{_CONSISTENCY_RUNS} runs share the most common schema")
    for signature, count in outcomes.most_common():
        print(f"  {count}x {signature}")
    assert outcomes.total() == _CONSISTENCY_RUNS


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["text-generation/gemma-4-31B-it", "text-generation/Kimi-K2.6"])
@pytest.mark.parametrize(
    ("locale", "columns", "kind"),
    [
        ("de", "Nummer, Datum und Betrag", "Rechnung"),
        ("en", "number, date and amount", "invoice"),
        ("fr", "numéro, date et montant", "facture"),
        ("it", "numero, data e importo", "fattura"),
    ],
)
async def test_general_columns_give_one_row_per_invoice_with_its_total(
    model: str, locale: str, columns: str, kind: str
) -> None:
    """General column names fit line items as well, so only the kind of record keeps the invoice in one row."""
    llm_config, t = LLMConfig(model_name=model), LocaleHandler(locale)
    llm, _ = llm_config.to_llama_index()
    schema = await RecordSchemaBuilder.build(columns, llm, t, record_kind=kind)
    result = await RecordExtractor.extract(schema, _document(_INVOICE_WITH_TAX), llm, llm_config, t)

    amounts = [value for record in result.records for value in record.values.values() if isinstance(value, float | int)]
    assert len(result.records) == 1
    assert amounts == [2168.30]


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["text-generation/gemma-4-31B-it", "text-generation/Kimi-K2.6"])
@pytest.mark.parametrize(
    ("locale", "columns", "kind"),
    [
        ("de", "Beschreibung und Betrag", "Rechnungsposition"),
        ("en", "description and amount", "invoice line item"),
        ("fr", "description et montant", "ligne de facture"),
        ("it", "descrizione e importo", "posizione di fattura"),
    ],
)
async def test_line_items_keep_every_detailed_line(model: str, locale: str, columns: str, kind: str) -> None:
    llm_config, t = LLMConfig(model_name=model), LocaleHandler(locale)
    llm, _ = llm_config.to_llama_index()
    schema = await RecordSchemaBuilder.build(columns, llm, t, record_kind=kind)
    result = await RecordExtractor.extract(schema, _document(_INVOICE_WITH_TAX), llm, llm_config, t)

    amounts = [value for record in result.records for value in record.values.values() if isinstance(value, float | int)]
    assert {368.00, 276.00, 736.00, 625.85} <= set(amounts)


_INVOICE_WITH_HOSTING = """# Rechnung 2026-071

Helvetic IT Supplies AG, Datum: 31.07.2026

| Pos. | Beschreibung | Anz. | Preis CHF | % | Betrag CHF |
|------|--------------|------|-----------|---|------------|
| 1 | Webdomain helvetic.example | 1 | 5.60 | 12 | 4.93 |
| 2 | Datenbank 1 GiB | 1 | 5.40 | 12 | 4.75 |
| 3 | Monitoring Unit | 1 | 13.30 | 12 | 11.70 |
| 4 | Managed Kubernetes 1 x 37.40 CHF = 37.40 CHF Loadbalancer 2 x 61.60 CHF = 123.20 CHF | 1 | 160.60 | 12 | 141.33 |
| 5 | AI on Demand: olmOCR 0.0082 x 0.29 CHF = 0.0024 CHF bge-m3 10.334 x 0.10 CHF = 1.0334 CHF | 1 | 1.04 | 12 | 0.91 |

| Zwischentotal | 163.62 |
| MWST 8.1 % | 13.25 |
| Rechnungsbetrag | 176.87 |
"""


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["text-generation/gemma-4-31B-it", "text-generation/Kimi-K2.6"])
@pytest.mark.parametrize(
    "columns", ["Beschreibung der Position, Betrag", "invoice number, invoice date, description, amount, currency"]
)
@pytest.mark.parametrize(("product", "amount"), [("AI on Demand", 0.91), ("Managed Kubernetes", 141.33)])
async def test_a_condition_on_one_product_keeps_only_its_line_with_its_amount(
    model: str, columns: str, product: str, amount: float
) -> None:
    llm_config, t = LLMConfig(model_name=model), LocaleHandler("de")
    llm, _ = llm_config.to_llama_index()
    schema = await RecordSchemaBuilder.build(columns, llm, t, record_kind="Rechnungsposition")
    result = await RecordExtractor.extract(
        schema, _document(_INVOICE_WITH_HOSTING), llm, llm_config, t, f"Positionen für {product}"
    )

    amounts = [value for record in result.records for value in record.values.values() if isinstance(value, float | int)]
    assert amounts == [amount]


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["text-generation/gemma-4-31B-it", "text-generation/Kimi-K2.6"])
async def test_a_line_item_without_an_amount_does_not_get_the_invoices_total(model: str) -> None:
    llm_config, t = LLMConfig(model_name=model), LocaleHandler("en")
    llm, _ = llm_config.to_llama_index()
    schema = await RecordSchemaBuilder.build(
        "invoice number, invoice date, description, amount, currency", llm, t, record_kind="line item"
    )
    invoice = _INVOICE_WITH_HOSTING.replace("| 1 | 1.04 | 12 | 0.91 |", "| | | | |")
    result = await RecordExtractor.extract(
        schema, _document(invoice), llm, llm_config, t, 'description contains "AI on Demand"'
    )

    assert len(result.records) == 1
    assert not [value for value in result.records[0].values.values() if isinstance(value, float | int)]


def _hotel_bill(number: int, payments: tuple[str, ...] = ("-1,476.00",)) -> str:
    """Six nights, each with its own date and amounts, and the total shown only as the payments that settle it."""
    nights = "\n".join(
        f"| {day}/4/2026 | Übernachtung | {price:.2f} | | |\n| {day}/4/2026 | Kurtaxe | 27.50 | | |"
        for day, price in enumerate([191.00, 202.00, 213.00, 224.00, 235.00, 246.00], start=1)
    )
    settled = "\n".join(f"| 7/4/2026 | Kreditkarte | | {payment} | |" for payment in payments)
    return f"""Hotel Seeblick AG

Uferweg 3, 6000 Musterstadt

Gast: Alex Beispiel

Anreise 01.04.2026  Abreise 07.04.2026

Rechnung {number}

| Datum | Leistung | Belastung | Gutschrift | Saldo |
|:---|:---|:---|:---|:---|
{nights}
{settled}

Saldo CHF 0.00
"""


_RECEIPT_SCHEMA = RecordSchema(
    fields=[
        RecordField(name="merchant", type="string", description="Name of the merchant that issued the receipt."),
        RecordField(name="date", type="string", description="Receipt date as YYYY-MM-DD."),
        RecordField(
            name="total",
            type="number",
            description="Final total amount of the receipt, written without currency symbol or thousands separator.",
        ),
        RecordField(name="currency", type="string", description="Currency of the total, as printed or its ISO code."),
    ]
)

_REFUND = """SHOPMART City

REFUND RECEIPT 2026-04-02 14:02

Sweater -49.90
Socks -9.90

TOTAL CHF -59.80
Refunded to card *1111
"""


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["text-generation/gemma-4-31B-it", "text-generation/Kimi-K2.6"])
@pytest.mark.parametrize(("locale", "kind"), [("de", "Beleg"), ("en", "receipt"), ("fr", "reçu"), ("it", "ricevuta")])
@pytest.mark.parametrize(
    ("text", "totals"),
    [
        (_hotel_bill(7781), [1476.00]),
        (_hotel_bill(7781) + "\n<!-- PageBreak -->\n\n" + _hotel_bill(7782), [1476.00, 1476.00]),
        (_hotel_bill(7781, payments=("-400.00", "-1,076.00")), [1476.00]),
        (_REFUND, [-59.80]),
    ],
    ids=["one bill", "two bills in one file", "paid in two parts", "refund"],
)
async def test_a_receipt_is_one_row_with_its_total(
    model: str, locale: str, kind: str, text: str, totals: list[float]
) -> None:
    """The nights of a hotel bill look like records of their own, and its total stands there only as a payment."""
    llm_config = LLMConfig(model_name=model)
    llm, _ = llm_config.to_llama_index()
    schema = _RECEIPT_SCHEMA.model_copy(update={"record_kind": kind})
    result = await RecordExtractor.extract(
        schema, _document(text, "Receipt"), llm, llm_config, LocaleHandler(locale), document_condition="only receipts"
    )

    assert [record.values["total"] for record in result.records] == totals


_POSITIONS_WITH_DISCOUNT = """# Rechnung T-260831-0001

Muster Hosting AG, Beispielstrasse 1, 8000 Zürich
Rechnungsdatum: 31.08.2026

| Pos. | Beschreibung | Menge | Einzelpreis | {discount} | Betrag CHF |
|---|---|---|---|---|---|
| 1 | Webhosting | 1.00 | 5.60 | 13.0 | 4.87 |
| 2 | Domain beispiel.ch | 1.00 | 5.40 | 13.0 | 4.70 |
| 3 | Mailserver | 1.00 | 13.30 | 13.0 | 11.57 |

| Zwischensumme | 21.14 |
| MWST 8.1 % | 1.71 |
| Total CHF | 22.85 |
"""


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["text-generation/gemma-4-31B-it", "text-generation/Kimi-K2.6"])
@pytest.mark.parametrize("discount", ["Rabatt", "%"])
@pytest.mark.parametrize(
    ("locale", "columns", "kind"),
    [
        ("de", "Position, Betrag (netto), MWST-Satz, MWST-Betrag", "Rechnungsposition"),
        ("en", "position, net amount, VAT rate, VAT amount", "invoice line item"),
        ("fr", "position, montant net, taux de TVA, montant de TVA", "ligne de facture"),
        ("it", "posizione, importo netto, aliquota IVA, importo IVA", "posizione di fattura"),
    ],
)
async def test_a_discount_is_never_a_vat_rate_and_no_vat_amount_is_computed(
    model: str, discount: str, locale: str, columns: str, kind: str
) -> None:
    llm_config, t = LLMConfig(model_name=model), LocaleHandler(locale)
    llm, _ = llm_config.to_llama_index()
    schema = await RecordSchemaBuilder.build(columns, llm, t, record_kind=kind)
    document = _document(_POSITIONS_WITH_DISCOUNT.format(discount=discount))
    result = await RecordExtractor.extract(schema, document, llm, llm_config, t)

    [rate] = [field.name for field in schema.fields if VatRateCheck.is_vat_rate(field)]
    numbers = {value for record in result.records for value in record.values.values() if isinstance(value, float)}
    assert len(result.records) == 3
    assert {record.values[rate] for record in result.records} <= {8.1, None}
    assert {4.87, 4.70, 11.57} <= numbers
    assert not numbers & {0.63, 0.61, 1.50, 0.39, 0.38, 0.94}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "kinds", "meaning"),
    [
        (
            "de",
            "Art (Abonnement oder Auftrag, erkennbar am Positionstext oder an separater Kennzeichnung)",
            "undefined",
        ),
        ("en", "type (covered or chargeable, identifiable from the item text)", "undefined"),
        ("fr", "type (abonnement ou commande, reconnaissable au texte de la ligne)", "undefined"),
        ("it", "tipo (abbonamento o ordine, riconoscibile dal testo della voce)", "undefined"),
        ("de", "Art (Abonnement: pro Monat verrechnet, Auftrag: nach Stunden verrechnet)", "defined"),
        ("en", "type (hardware or software)", "evident"),
    ],
)
async def test_where_a_kind_can_be_recognised_explains_no_kind(locale: str, kinds: str, meaning: str) -> None:
    """Told the kinds were recognisable from the item text, the model took them for self-evident and sorted the lines
    of one subscription into orders."""
    llm, _ = LLMConfig(model_name="text-generation/Kimi-K2.6").to_llama_index()

    schema = await RecordSchemaBuilder.build(f"number, {kinds}, amount", llm, LocaleHandler(locale))

    assert [field.meaning for field in schema.fields if field.meaning != "plain"] == [meaning]
