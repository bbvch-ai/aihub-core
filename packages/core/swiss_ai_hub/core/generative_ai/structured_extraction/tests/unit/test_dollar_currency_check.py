import pytest

from swiss_ai_hub.core.generative_ai.structured_extraction.dollar_currency_check import DollarCurrencyCheck
from swiss_ai_hub.core.generative_ai.structured_extraction.record_field import RecordField
from swiss_ai_hub.core.generative_ai.structured_extraction.record_schema import RecordSchema

pytestmark = pytest.mark.unit

_SCHEMA = RecordSchema(
    fields=[
        RecordField(name="total", type="number", description="Total"),
        RecordField(name="currency", type="string", description="Currency code"),
    ]
)


def _currency(text: str, answered: str | None = "USD", title: str = "") -> str | None:
    check = DollarCurrencyCheck.for_document(_SCHEMA, text, title)
    [record] = check.checked([{"total": 40.82, "currency": answered}])
    assert record["total"] == 40.82
    return record["currency"]


@pytest.mark.parametrize(
    "text",
    [
        "190 Ste-Catherine\n514-555-0142\nTPS 5% $1.78\nTVQ 9.975% $3.54\nTotal $40.82",
        "468 Rue McGill\nT.P.S: $1.03\nT.V.Q: $2.06\nTotal $23.76",
        "45 Carlton Street\nToronto, ON Canada\n| HST | $4.73 |\n| TOTAL | $41.13 |",
        "| TPS/GST RM | $14.76 |\n| TVQ/PST RM | $29.45 |",
        "H.S.T. 13% 4.73\nTotal $41.13",
        "HST13% $4.73",
        "HST\n$4.73\nTotal $41.13",
        "Calgary, AB\nGST 5% $1.00\nTotal $21.00",
        "Calgary T2P 1J9\nGST 5.0 % $1.00\nTotal $21.00",
        "Canada\nG.S.T. (5%) $1.00\nTotal $21.00",
        "Toronto\nHST incl. 1.30\nTotal $11.30",
        "Montréal QC H3B 1A7\nTPS 5% $1.00\nTotal $21.00",
        "Regina, SK\nGST 5% $1.00\nTotal $21.00",
        "Yellowknife, NT\nGST 5% $1.00\nTotal $21.00",
        "Hotel Vancouver\nGST 5% $1.00\nPST 7% $1.40\nTotal $22.40",
    ],
)
@pytest.mark.parametrize("answered", ["USD", "$", "US$", "US dollars"])
def test_should_be_canadian_dollars_when_canadian_tax_is_charged(text: str, answered: str) -> None:
    assert _currency(text, answered) == "CAD"


@pytest.mark.parametrize(
    "text",
    [
        "1234 N Highland St\nArlington, VA 22201\nTotal $19.23",
        "New York NY 10001-2345\nTotal $19.23",
        "Boise ID 83702\nTotal $19.23",
        "San Francisco, CA\nTotal $19.23",
        "Hosting US$ 20.00, total $20.00",
        "Amount (USD)\n$20.00",
        "Total 20.00 USD, paid $20.00",
        "Total 20 US dollars ($20)",
        "Total $US 20.00",
        "Montant en dollars américains : 20,00 $",
    ],
)
@pytest.mark.parametrize("answered", ["USD", "$"])
def test_should_be_us_dollars_when_printed_or_issued_in_the_united_states(text: str, answered: str) -> None:
    assert _currency(text, answered) == "USD"


@pytest.mark.parametrize(
    "text",
    [
        "HARBOUR CAFE\nFlat white $5.50\nTotal $5.50",
        "Sydney\nGST $0.50\nTotal $5.50",
        "Terminal ID 48291\nTotal $5.50",
        "SOUP, OR SALAD $5.50",
        "Dr. Ann Lee, MD\nTotal $80.00",
        "CANADA DRY GINGER ALE $2.50",
        "Order 10:45 HST 09/18/2024\nTotal $5.50",
        "Bill to: Acme, Toronto, ON M5B 1J2\nTotal $500.00",
        "Bill to: Acme, Toronto, ON M5B 1J2\nGST/HST 0.00\nTotal $500.00",
        "Bill to: Acme, Toronto, ON M5B 1J2\nHST 0% $0.00.\nTotal $500.00",
        "Montréal\nTVQ $2.06\nHead office: Lorton, VA 22079\nTotal $23.76",
    ],
)
@pytest.mark.parametrize("answered", ["USD", "$"])
def test_should_stay_a_dollar_sign_when_the_document_settles_nothing(text: str, answered: str) -> None:
    assert _currency(text, answered) == "$"


@pytest.mark.parametrize(
    "text",
    [
        "| Hotel Toronto | CAD 240.00 |\n| Five Guys, Arlington, VA 22201 | $19.23 |",
        "Toronto, ON\nTotal $5,000.00\nAll prices in US funds\nGST/HST No. 123456789 RT0001",
        "Toronto, ON\nHST 13% $650.00\nTotal $5,650.00 US",
        "Austin, TX 78701\n| 1.00 | CDN bandwidth | $500.00 |",
        "Austin, TX 78701\n| 8.50 | CAD drafting | $680.00 |",
        "San Francisco, CA 94103\nGST/HST No. 712345678 RT9999\nTotal $96.00",
        "Hosting US\\$ 96.00",
        "Betrag in amerikanischen Dollar: 96.00",
        "Las Vegas, Nevada 89109, United States\nTotal $80.00",
        "Washington, D.C. 20001\nTotal $80.00",
        "All amounts are in United States dollars. Fee $5,000.00\nHST 13% $650.00",
        "Montant en dollars des États-Unis : 100,00 $\nTVQ 9,975 % 9,98",
        "Betrag US-$ 5'000.00",
        "Total USD = $500.00",
        "San Francisco, CA 94103\nVAT 8.1% $7.78\nTotal $103.78",
        "Wilmington, DE 19801\nTotal $80.00",
    ],
)
def test_should_keep_us_dollars_the_document_supports(text: str) -> None:
    assert _currency(text) == "USD"


@pytest.mark.parametrize(
    "text",
    [
        "Bruttodividende $ 120.00\nQST 15% $ 18.00",
        "GST/HST: exempt\nTotal $500.00",
        "<tr><td>GST/HST</td><td rowspan=1 colspan=1>$0.00</td></tr>\nTotal $500.00",
        "10:45 AM (HST)\n$80.00",
        "Perth, WA 6000\nGST 10% $5.00\nTotal $55.00",
        "Darwin, NT 0800\nGST 10% $5.00\nTotal $55.00",
        "Amsterdam, NL\nGST 9% $5.00\nTotal $55.00",
        "Sydney\nGST $5.00\nBill to: Acme, Austin, TX 78701\nTotal $55.00",
        "Herisau, AR\nTotal $55.00",
        "The client shall pay us $5,000.00",
        "Montréal, CA\nTotal $40.00",
        "USA | QST 15% | $18.00\nCanada | QST 25% | $5.00",
        "Sydney\nGST 10% $5.00\nBill to: Acme, Toronto, ON M5B 1J2\nTotal $55.00",
        "Hong Kong\nTERMINAL ID 84829\nTotal $58.00",
        "Hong Kong\nKurs USD/CHF 0.88\nTotal $58.00",
        "Perth, WA, 6000\nTotal $55.00",
        "Muster GmbH, DE 10115 Berlin\nTotal $55.00",
        "GST 5% $1.00\nTotal $21.00",
        "Check-in 10:45 PST\nGST 5% $1.00\nTotal $21.00",
        "TPS 5% $1.00\nTotal $21.00",
        "Manila\nPST 7% $1.40\nTotal $21.40",
        "Five Guys, Arlington, VA\nTotal $19.23\n\nMontréal\nTVQ $2.06\nTotal $23.76",
    ],
)
@pytest.mark.parametrize("answered", ["USD", "$"])
def test_should_not_take_a_lookalike_for_a_country(text: str, answered: str) -> None:
    assert _currency(text, answered) == "$"


@pytest.mark.parametrize(
    "text",
    [
        "TPS 5% 1.78\nTVQ 9.975% 3.54\nTotal 40.82",
        "TVQ 9.975% $3.54\nVISA 1 USD = 1.36 CAD\nTotal $40.82",
        "Toronto, Ontario, CA\nHST 13% $4.73\nTotal $41.13",
        "TVQ 1023456789 TQ0001 $3.54\nTotal $40.82",
        "Total CAD $22.60\nHST 13% $2.60",
    ],
)
def test_should_follow_canadian_tax_whatever_else_looks_american(text: str) -> None:
    assert _currency(text) == "CAD"


@pytest.mark.parametrize("answered", ["USD", "$", "CAD"])
def test_should_keep_the_answer_when_canadian_tax_and_us_dollars_are_both_printed(answered: str) -> None:
    assert _currency("Hotel USD 240.00\nMontréal\nTVQ $3.54\nTotal $40.82", answered) == answered


@pytest.mark.parametrize("answered", ["CAD", "AUD", "MXN", "CHF", "EUR", "", None, "see page 4"])
def test_should_keep_any_other_answer(answered: str | None) -> None:
    assert _currency("Arlington, VA 22201\nTotal $19.23", answered) == answered
    assert _currency("HARBOUR CAFE\nTotal $5.50", answered) == answered


@pytest.mark.parametrize("text", ["Rechnung\nBetrag 20.00", "Total CHF 20.00", "Total € 20.00", ""])
def test_should_keep_the_answer_when_no_dollar_is_printed(text: str) -> None:
    assert _currency(text) == "USD"


def test_should_keep_a_dollar_sign_when_a_canadian_vendor_bills_the_united_states() -> None:
    text = "Maple Ltd, Toronto, ON M5B 1J2\nBill to: Acme, Austin, TX 78701\nTotal $500.00"

    assert _currency(text, "$") == "$"


def test_should_keep_a_dollar_sign_when_a_taxed_total_abroad_is_also_given_in_us_dollars() -> None:
    assert _currency("Sydney\nGST $5.00\nTotal $55.00 (about US$ 36.00)", "$") == "$"


def test_should_keep_the_spelling_when_it_already_says_us_dollars() -> None:
    assert _currency("Hosting US$ 20.00", "US$") == "US$"


def test_should_trust_a_currency_named_in_the_title() -> None:
    assert _currency("Total $20.00", title="Invoices USD 2024") == "USD"


@pytest.mark.parametrize(
    ("name", "expected"),
    [("currency", True), ("total_currency_code", True), ("wahrung", True), ("ccy", True), ("total", False)],
)
def test_should_recognise_a_currency_field_by_its_name(name: str, expected: bool) -> None:
    assert DollarCurrencyCheck.is_currency(RecordField(name=name, type="string", description="d")) is expected


def test_should_leave_columns_that_hold_no_currency_alone() -> None:
    schema = RecordSchema(fields=[RecordField(name="remark", type="string", description="d")])
    records = [{"remark": "$"}, {"remark": "USD"}]

    assert DollarCurrencyCheck.for_document(schema, "Total $5.50").checked(records) == records


def test_should_count_only_what_it_changes_and_not_touch_the_given_records() -> None:
    check = DollarCurrencyCheck.for_document(_SCHEMA, "Total $5.50")
    records = [{"total": 1.0, "currency": currency} for currency in ("USD", "$", "CAD", None)]

    checked = check.checked(records)

    assert [record["currency"] for record in checked] == ["$", "$", "CAD", None]
    assert records[0]["currency"] == "USD"
    assert check.changed == 1


def test_should_not_count_a_dollar_sign_that_stays_one() -> None:
    check = DollarCurrencyCheck.for_document(_SCHEMA, "Montréal\nTVQ $2.06\nHead office: Lorton, VA 22079")

    assert check.checked([{"total": 1.0, "currency": "$"}]) == [{"total": 1.0, "currency": "$"}]
    assert check.changed == 0
