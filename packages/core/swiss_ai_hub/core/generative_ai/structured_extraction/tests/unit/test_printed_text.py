import time

import pytest

from swiss_ai_hub.core.generative_ai.structured_extraction.printed_text import PrintedText

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("| Hosting | **Abonnement** | 100.00 |", "abonnement"),
        ("<tr><td>Hosting</td><td>Abonnement</td></tr>", "Abonnement"),
        ("Zusatz-\nleistung", "Zusatzleistung"),
        ("Abonne\u00adment", "Abonnement"),
        ("T\u2011Regie", "T-Regie"),
        ("Zusa\u0308tzliche Arbeit", "Zusätzliche Arbeit"),
        ("Zusätzliche<br>Arbeit", "Zusätzliche Arbeit"),
        ("Work &amp; Travel", "Work & Travel"),
        ("add\\_on", "add_on"),
        ("**Regie** Arbeit", "Regie Arbeit"),
        ("| 1 | Mt. |", "1 Mt."),
        ("Auftrag Nr. 4711\nMigration Auftrag 900.00", "Auftrag"),
        ("Abonnement: 120.00 CHF", "Abonnement"),
        ("Abonnement: 1500 CHF", "Abonnement"),
        ("Abonnement: 1'500.00", "Abonnement"),
        ("Abonnement: 3 Monate", "Abonnement"),
        ("| Nr. | Abonnement |", "Abonnement"),
        ("C++ (Support)", "C++"),
        ("Abonnement: 2026-01-01 - 2026-12-31", "Abonnement"),
        ("Rabatt < 5 %, Abonnement Hosting > 100 CHF", "Abonnement"),
        ("Total <100 | Abonnement | >50", "Abonnement"),
    ],
)
def test_a_word_is_found_as_a_reader_sees_it(text: str, value: str) -> None:
    assert PrintedText(text).has(value)


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("Managed Hosting", "subscription"),
        ("Auftragsnummer 4711", "Auftrag"),
        ("Order No. 88213", "order"),
        ("Your order: 4711", "Order"),
        ("Order: 2026-0815", "Order"),
        ("<!-- order --> Hosting", "order"),
        ('<img alt="order">Hosting', "order"),
        ("Auftrag: AB-2026/17 vom 3. Mai", "Auftrag"),
        ("| Order number | 4711 |", "order"),
        ("Auftrag Nr. 4711", "Auftrag"),
        ("N° de commande 4711", "commande"),
        ("Commande n° 4711", "commande"),
        ("Ordine n. 4711", "ordine"),
        ("Numero ordine: 4711", "ordine"),
        ("", "order"),
        ("Hosting", " "),
    ],
)
def test_a_word_that_is_missing_or_only_names_a_number_is_not_found(text: str, value: str) -> None:
    assert not PrintedText(text).has(value)


def test_a_long_run_of_characters_does_not_hold_up_the_reading() -> None:
    """An embedded image is one word of a hundred thousand letters; tried from each of them, it took minutes."""
    started = time.monotonic()

    PrintedText("No. " + "a" * 100_000 + " " + "Order: " + "b" * 100_000).has("order")

    assert time.monotonic() - started < 2
