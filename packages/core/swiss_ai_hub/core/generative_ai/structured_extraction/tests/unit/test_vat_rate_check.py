import io
import time

import pytest
from openpyxl import Workbook

from swiss_ai_hub.core.generative_ai.document.loaders.xlsx_markdown_converter import XlsxMarkdownConverter
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_record import RecordValue
from swiss_ai_hub.core.generative_ai.structured_extraction.record_field import RecordField
from swiss_ai_hub.core.generative_ai.structured_extraction.record_schema import RecordSchema
from swiss_ai_hub.core.generative_ai.structured_extraction.vat_rate_check import VatRateCheck

pytestmark = pytest.mark.unit

_SCHEMA = RecordSchema(
    fields=[
        RecordField(name="net", type="number", description="Net amount"),
        RecordField(name="vat_rate", type="number", description="VAT rate in percent"),
    ]
)

_LINES = "| Pos | Text | {discount} | CHF |\n|---|---|---|---|\n| 1 | Hosting | 13.0 | 4.87 |\n\n"


def _rate(text: str, rate: RecordValue) -> RecordValue:
    [record] = VatRateCheck.for_document(_SCHEMA, text).checked([{"net": 4.87, "vat_rate": rate}])
    assert record["net"] == 4.87
    return record["vat_rate"]


@pytest.mark.parametrize(
    "text",
    [
        "Total 100.00\nMWST 8.1 % 8.10",
        "Alle Preise exkl. 8.1 % MWST.",
        "Alle Preise exkl. 8,1% MwSt.",
        "MWST-Satz: 8.10 %",
        "MWST\n8.1 %",
        "TVA 8.1 %",
        "IVA 8.1 %",
        "zzgl. 8.1 Prozent Mehrwertsteuer",
        "Verrechnungssteuer 8.1 %",
        "Rabatt 13 %, zuzüglich MWST 8.1 %",
        "13 % Rabatt, 8.1 % MWST",
        "| Zwischensumme | 100.00 |\n| MWST 8.1 % | 8.10 |",
        "| Netto | 100.00 | |\n| MWST | 8.1 % | 8.10 |",
        "| Pos | MWST % | CHF |\n|---|---|---|\n| 1 | 8.1 | 100.00 |",
        "<table>| Pos | MWST-Satz | CHF |\n|---|---|---|\n| 1 | 8.1 | 100.00 |</table>",
        "| Satz | Netto | MWST |\n|---|---|---|\n| 8.1 % | 100.00 | 8.10 |",
        "MWST-Übersicht\n\n| Satz | Basis |\n|---|---|\n| 8.1 % | 100.00 |",
        "invoice;vat_rate;amount\nA-1;8.1;100.00\nA-2;2.6;50.00",
        "invoice,vat_rate,amount\nA-1,8.1,100.00\nA-2,2.6,50.00",
        "pos,discount,vat\n1,13 %,8.1 %",
        "Total 100,00\nMWST 8,1 % 8,10",
        "MWST 8,1 % von CHF 100,00: 8,10",
        "zzgl. 8,1 % USt. auf 100,00 EUR",
        "Netto 100,00, MWST 8,1 %, Total 108,10",
        "TVA 8,1 %; total 108,10; net 100,00",
        "Hosting, Domain, Support\nMWST 8,1 % 8,10",
        "Steuern 8.1 %",
        "Taxes 8.1 %",
        "M.W.St. 8.1 %",
        "Mw.-St. 8.1 %",
        "MwSt.-Satz 8.1 %",
        "T.V.A. 8.1 %",
        "MWST8.1%",
        "MwSt.8.1%",
        "Rabatt 5 %, 8.1 % exkl. MWST",
        "Unter Abzug von 8.1 % MWST",
        "Preise inkl. gesetzl. MwSt. Satz 8.1 %",
        "| Position | % | CHF |\n|---|---|---|\n| zzgl. MWST | 8.1 | 8.10 |",
        "| Netto | 100.00 | |\n| inkl. MWST | 8.1 % | 8.10 |",
        "| Satz | exkl. MWST | inkl. MWST |\n|---|---|---|\n| 8.1 | 100.00 | 108.10 |",
        "| Preis exkl. MWST | MWST % |\n|---|---|\n| 100.00 | 8.1 |",
        "| Pos | MWST-Satz | CHF |\n|---|---|---|\n| 1 | 0.081 | 100 |",
        "| Pos | MWST | CHF |\n|---|---|---|\n| 1 | 0.081 | 100 |",
        "| Netto | 100 |\n| MWST | 0.081 |",
        "invoice;vat_rate;amount\nA-1;0,081;100,00",
    ],
)
def test_a_rate_the_document_labels_as_tax_is_kept(text: str) -> None:
    assert _rate(text, 8.1) == 8.1


@pytest.mark.parametrize(
    "text",
    [
        _LINES.format(discount="Rabatt") + "| MWST 8.1 % | 0.39 |",
        _LINES.format(discount="%") + "| MWST 8.1 % | 0.39 |",
        _LINES.format(discount="%") + "Alle Preise exkl. MWST.",
        "Alle Preise exkl. MWST.\n\n" + _LINES.format(discount="%"),
        "Rabatt 13 %, zuzüglich MWST 8.1 %",
        "13 % Rabatt, 8.1 % MWST",
        "Rabatt 13 %\nMWST 8.1 %",
        "| Pos | Text | Rabatt | CHF |\n|---|---|---|---|\n| 1 | VAT consulting | 13 % | 4.87 |",
        "| Pos | Text | Menge | % |\n|---|---|---|---|\n| 1 | Steuerberatung | 1.00 | 13 % |",
        "Bei Zahlung innert 10 Tagen 13 % Skonto.",
        "Alle Preise exkl. MWST. Bei Zahlung innert 10 Tagen 13 % Abzug.",
        "Alle Preise exkl. MWST in Franken. Bei Zahlung innert 10 Tagen 13 % weniger",
        "Preise exkl. MWST, 13 % Reduktion",
        "Kundenrabatte 13 %, exkl. MWST",
        "TVA non comprise, 13 % de réduction",
        "Total excl. VAT, 13% off",
        "| Pos | Text | % | CHF |\n|---|---|---|---|\n| 1 | Hosting exkl. MWST | 13.0 | 4.87 |",
        "pos,text,percent,amount\n1,Hosting exkl. MWST,13,4.87",
        "invoice;discount;amount\nA-1;13;100.00\nA-2;13;50.00",
        *(
            f"| Pos | {heading} | % | CHF |\n|---|---|---|---|\n| 1 | 13.00 | 13.0 | 11.31 |"
            for heading in (
                "Preis exkl. MWST",
                "Preis inkl. MWST",
                "Preis zzgl. MWST",
                "Price incl. VAT",
                "Amount before tax",
                "Prix TVA comprise",
                "Prezzo IVA inclusa",
            )
        ),
        "pos,price_incl_vat,percent\n1,13.00,13",
        "| Pos | Text | % | CHF |\n|---|---|---|---|\n| 1 | Hosting inkl. MWST | 13.0 | 4.87 |",
        "| Pos | Text | % | CHF |\n|---|---|---|---|\n| 1 | Hosting inkl. MWST | 13 % | 4.87 |",
        "| Hosting | 13 % |\n| Total inkl. MWST | 13.00 |",
        "Rabatt: 13\nTotal inkl. MWST 13.00",
        "| Pos | % | MWST |\n|---|---|---|\n| 1 | 13 | 0.13 |",
        "",
    ],
)
def test_a_percentage_the_document_does_not_label_as_tax_is_emptied(text: str) -> None:
    assert _rate(text, 13.0) is None


_POSITIONS = (
    "| Pos. | Beschreibung | Anz. | Preis | % | Betrag |\n|---|---|---|---|---|---|\n"
    "| 1 | Webdomain | 1.00 | 5.60 | 13 | 4.87 |\n{between}| 2 | Datenbank | 1.00 | 5.40 | 13 | 4.70 |\n"
)
_FOOTER = "\nMWST 8.10 % auf 1'219.24 = 98.76"


@pytest.mark.parametrize(
    "note",
    [
        "Reseller Rabatt 13 %",
        "Alle Preise exkl. MWST 13 % Reseller Rabatt",
        "Alle Preise exkl. MWST. 13 % Reseller Rabatt",
        "Alle Preise exkl. MWST. 13 % Partnerkondition",
        "Preise in CHF exkl. MWST - 13 % Reseller Rabatt",
        "Reseller Rabatt auf alle Abos: 13 % MWST exkl.",
        "Reseller Rabatt, 13 % exkl. MWST",
        "Reseller Rabatt CHF 182.18 (13 %) exkl. MWST",
        "Reseller 13 %, Preise exkl. MWST",
        "Partnerkonditionen 13 %. Preise exkl. gesetzl. MWST",
        "Reseller 13 %, TVA non comprise",
    ],
)
def test_a_discount_beside_a_note_on_prices_is_no_tax_rate(note: str) -> None:
    text = f"{note}\n\n{_POSITIONS.format(between='')}{_FOOTER}"

    assert _rate(text, 13.0) is None
    assert _rate(text, 8.1) == 8.1


@pytest.mark.parametrize("note", ["13 % exkl. MWST", "Alle Preise exkl. MWST. 13 % auf alle Abos"])
@pytest.mark.parametrize(
    "stated",
    [
        "| Pos | Preis | MWST % |\n|---|---|---|\n| 1 | 100.00 | 8.1 |",
        "| Pos | Preis | MWST-Satz |\n|---|---|---|\n| 1 | 100.00 | 0.081 |",
        "| Satz | exkl. MWST | inkl. MWST |\n|---|---|---|\n| 8.1 | 100.00 | 108.10 |",
        "| Rechnung 1 | | |\n| Pos | Preis | MWST % |\n| 1 | 100.00 | 8.1 |",
        "| Netto | 100.00 |\n| MWST-Satz | 8.1 |",
        "MWST-Satz: 8.1",
    ],
)
def test_a_rate_stated_without_a_percent_sign_rules_out_a_discount_beside_a_note(note: str, stated: str) -> None:
    text = f"{note}\n\n{stated}"

    assert _rate(text, 13.0) is None
    assert _rate(text, 8.1) == 8.1


@pytest.mark.parametrize("note", ["Reseller 13 %, Preise exkl. MWST", "Alle Preise exkl. MWST. 13 % Reseller Rabatt"])
def test_a_discount_beside_a_note_on_prices_is_no_tax_rate_without_a_stated_rate_either(note: str) -> None:
    assert _rate(note, 13.0) is None


@pytest.mark.parametrize("row", ["| | | | | MWST | 98.76 |\n", "| MWST | MWST | MWST | MWST | MWST | 98.76 |\n"])
def test_a_line_of_the_totals_between_positions_does_not_head_their_columns(row: str) -> None:
    text = _POSITIONS.format(between=row) + _FOOTER

    assert _rate(text, 13.0) is None
    assert _rate(text, 8.1) == 8.1


@pytest.mark.parametrize(
    "text",
    [
        "MWST 8.1 % 8.10\nMWST 2.6 % 1.30",
        "Hosting exkl. 2.6 % MWST\nMWST 8.1 % 8.10",
        "Total inkl. MWST 2.6 %\nMWST 8.1 % 8.10",
        "Total inkl. MWST (2.6 %)\nMWST 8.1 % 8.10",
        "Total inkl. MwSt. 2.6 %\nMWST 8.1 % 8.10",
        "Total inkl. MWST. 2.6 % CHF 1.30\nMWST 8.1 % 8.10",
        "Total inkl. MwSt. 2.6 Prozent auf 50.00\nMWST 8.1 % 8.10",
        "Preise exkl. MWST zum Satz von 2.6 %\nMWST 8.1 % 8.10",
        "| Satz | Basis | MWST |\n|---|---|---|\n| 8.1 % | 100.00 | 8.10 |\n| 2.6 % | 50.00 | 1.30 |",
    ],
)
def test_every_rate_of_a_document_with_two_is_kept(text: str) -> None:
    assert _rate(text, 8.1) == 8.1
    assert _rate(text, 2.6) == 2.6


@pytest.mark.parametrize(
    "text",
    [
        "Preise 8.1 % exkl. MWST",
        "Alle Preise exkl. MWST, derzeit 8.1 %",
        "Total MWST 8.10\nAlle Preise exkl. MWST, derzeit 8.1 %",
        "inkl. MwSt. 8.1 %",
        "inkl. MWST 8.1 %, Rabatt 5 %",
        "inkl. MWST 8.1 % Rabatt 5 %",
    ],
)
def test_a_rate_beside_a_note_on_prices_is_kept_when_no_other_is_stated(text: str) -> None:
    assert _rate(text, 8.1) == 8.1


def test_a_rate_the_document_never_states_is_emptied() -> None:
    assert _rate("MWST 8.1 %", 7.7) is None


@pytest.mark.parametrize("rate", [0.081, "8.1 %", "8,1%", 0, 0.0, None])
def test_other_ways_to_write_a_stated_rate_are_kept(rate: RecordValue) -> None:
    assert _rate("MWST 8.1 %", rate) == rate


def test_a_german_rate_stored_as_a_fraction_is_kept_below_a_rate_heading() -> None:
    assert _rate("| Pos | MWST-Satz |\n|---|---|\n| 1 | 0.19 |", 19.0) == 19.0


def test_a_rate_in_a_workbook_is_kept_as_printed_and_as_stored() -> None:
    workbook = Workbook()
    workbook.active.append(["Pos", "MWST-Satz", "CHF"])
    workbook.active.append([1, 0.081, 100])
    workbook.active["B2"].number_format = "0.0%"
    file = io.BytesIO()
    workbook.save(file)
    text = XlsxMarkdownConverter.convert(file.getvalue())

    assert _rate(text, 8.1) == 8.1
    assert _rate(text, 0.081) == 0.081


def test_without_a_vat_rate_field_no_value_is_emptied() -> None:
    schema = RecordSchema(fields=[RecordField(name="discount", type="number", description="Discount in percent")])
    records: list[dict[str, RecordValue]] = [{"discount": 13.0}]

    assert VatRateCheck.for_document(schema, "Rabatt 13 %").checked(records) == records


def test_the_given_records_are_not_changed() -> None:
    record: dict[str, RecordValue] = {"net": 4.87, "vat_rate": 13.0}

    check = VatRateCheck.for_document(_SCHEMA, "Rabatt 13 %")
    check.checked([record])

    assert record["vat_rate"] == 13.0
    assert check.emptied == 1


@pytest.mark.parametrize(
    ("name", "is_rate"),
    [
        ("vat_rate", True),
        ("vat_rate_percent", True),
        ("tax_percentage", True),
        ("mwst_satz", True),
        ("vatRate", True),
        ("Steuersatz", True),
        ("corporate_name", False),
        ("vat_amount", False),
        ("discount_rate", False),
        ("private_rate", False),
        ("vat_number", False),
    ],
)
def test_the_vat_rate_column_is_recognised_by_its_name(name: str, is_rate: bool) -> None:
    assert VatRateCheck.is_vat_rate(RecordField(name=name, type="number", description="d")) is is_rate


@pytest.mark.parametrize(
    "text",
    [
        "_" * 200_000,
        "a_" * 100_000,
        "a" * 200_000,
        "| Hosting |\n" * 10_000 + "| 13.0 |\n" * 10_000,
        "| x |" + " |" * 50_000 + " 1 |" * 25_000,
        "MWST 8.1 % " * 20_000,
        "MWST" + " 8.1 %" * 30_000,
        "MWST 8,1 %, " * 20_000,
        "exkl. MWST 13 % " * 20_000,
        "exkl. " * 40_000 + "MWST 13 %",
    ],
    ids=[
        "underscores",
        "short words",
        "one long word",
        "text above numbers",
        "wide row",
        "many rates in a line",
        "one label",
        "commas",
        "notes on prices",
        "many notes before one label",
    ],
)
def test_the_time_stays_in_proportion_to_the_document(text: str) -> None:
    started = time.perf_counter()

    _rate(text, 13.0)

    assert time.perf_counter() - started < 5
