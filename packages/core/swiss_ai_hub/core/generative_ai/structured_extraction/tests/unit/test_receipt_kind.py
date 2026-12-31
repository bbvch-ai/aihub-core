import pytest

from swiss_ai_hub.core.generative_ai.structured_extraction.receipt_kind import ReceiptKind

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "kind",
    [
        *("receipt", "Hilton receipt", "receipt from Hilton", "invoice", "Hotel Bill", "overdue invoice", "receipts"),
        *("bill of the hotel", "receipt in CHF", "Rechnung im Anhang", "Rechnungen"),
        *("Beleg", "Hilton-Beleg", "Rechnung", "Hotelrechnung", "Quittung", "Kassenbon", "Beleg von Hilton"),
        *("reçu", "rec\u0327u", "facture", "facture d'hôtel", "note d’hôtel", "ticket de caisse"),
        *("ricevuta", "fattura", "fattura del fornitore", "scontrino", "conto dell'hotel"),
    ],
)
def test_a_whole_receipt_or_invoice_is_recognised(kind: str):
    assert ReceiptKind.matches(kind)


@pytest.mark.parametrize(
    "kind",
    [
        *(None, "", "invoice line item", "line item of an invoice", "receipt position", "invoice payment", "night"),
        *("payment", "refund", "credit note", "contract", "order", "expense", "account statement", "billing address"),
        *("bill of lading", "bill of materials", "bills of exchange", "credit card bill", "Berechnung"),
        *("Rechnungsposition", "Position der Rechnung", "Zahlung", "Gutschrift", "Vertrag", "Kreditkartenabrechnung"),
        *("ligne de facture", "paiement de la facture", "avoir", "contrat", "nuitée", "note de frais"),
        *("riga della fattura", "pagamento", "nota di credito", "contratto", "estratto conto", "conto bancario"),
    ],
)
def test_anything_else_is_not(kind: str | None):
    assert not ReceiptKind.matches(kind)
