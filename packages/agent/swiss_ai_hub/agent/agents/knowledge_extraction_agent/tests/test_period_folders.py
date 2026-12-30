"""A first reading's location loses the date folders that only repeat the period the request names (e2e N1 of #2349):
"invoice totals 2025" read as invoices/2025/** plus the period left out every undated invoice. Only literal date
folders of a path_glob that lie within the period are replaced, by `**`, so a location only ever matches more; a
folder dated outside or across the period, a regex, a folder that names more than a date and a path the message writes
stay as the model read them."""

import logging
from datetime import date

import pytest
from swiss_ai_hub.core.generative_ai import (
    PathDateRange,
)

from swiss_ai_hub.agent.capabilities.knowledge_documents.requested_location import RequestedLocation
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer

YEAR_2025 = PathDateRange(start=date(2025, 1, 1), end=date(2025, 12, 31))
Q1_2025 = PathDateRange(start=date(2025, 1, 1), end=date(2025, 3, 31))
SINCE_2024 = PathDateRange(start=date(2024, 1, 1))
MESSAGE = "invoice totals 2025"


def _reading(
    *globs: str, period: tuple[str | None, str | None] = ("2025-01-01", "2025-12-31")
) -> ExtractionRequestAnswer:
    return ExtractionRequestAnswer(
        is_table_request=True,
        confirms_sample=False,
        locations=[RequestedLocation(collection=None, path_glob=glob, path_regex=None) for glob in globs],
        fields="invoice number, total",
        period_start=period[0],
        period_end=period[1],
        instructions=None,
        calculation=None,
        document_kind=None,
        row_terms=None,
        document_terms=None,
    )


def test_without_a_period_the_reading_keeps_its_locations():
    reading = _reading("invoices/2025/**", period=(None, None))

    assert reading.without_period_folders(MESSAGE) == reading


def test_the_reading_widens_its_locations_and_drops_doubles():
    reading = _reading("invoices/2025/**", "invoices/2025/q1/**", "invoices/**", "statements/**")

    assert [location.path_glob for location in reading.without_period_folders(MESSAGE).locations] == [
        "invoices/**",
        "statements/**",
    ]


def test_a_location_widened_to_every_document_makes_the_whole_scope_the_place():
    """Keeping statements/** alone would read fewer documents than 2025/** and statements/** together did."""
    reading = _reading("2025/**", "statements/**")

    widened = reading.without_period_folders(MESSAGE)

    assert widened.locations == []
    assert widened.selection.any_of[0].path_glob is None
    assert widened.selection.path_date_range == YEAR_2025


def test_a_collection_keeps_its_widened_places_apart_and_never_widens_to_the_whole_scope():
    """A path starts inside its collection: `2025/**` of one collection widened to `**` is that whole collection, and
    the same widened glob in two collections stays two places."""
    reading = _reading("2025/**").model_copy(
        update={
            "locations": [
                RequestedLocation(collection="kb/finance", path_glob="2025/**", path_regex=None),
                RequestedLocation(collection="kb/legal", path_glob="2025/**", path_regex=None),
            ]
        }
    )

    widened = reading.without_period_folders(MESSAGE)

    assert [(location.collection, location.path_glob) for location in widened.locations] == [
        ("kb/finance", "**"),
        ("kb/legal", "**"),
    ]


def test_a_reading_with_nothing_to_widen_is_returned_as_it_is():
    reading = _reading("invoices/2024/**", "statements/**")

    assert reading.without_period_folders(MESSAGE) is reading


def test_widening_is_logged_with_the_locations_before_and_after(caplog: pytest.LogCaptureFixture):
    with caplog.at_level(logging.INFO):
        _reading("invoices/2025/**").without_period_folders(MESSAGE)

    assert "['invoices/2025/**'] widened to ['invoices/**']" in caplog.text


def test_a_leading_slash_that_widens_to_every_document_makes_the_whole_scope_the_place():
    """Review suggestion 4: `/**` matches every path, since a glob loses its leading slash before matching."""
    reading = _reading("/2025/**", "statements/**")

    assert reading.without_period_folders(MESSAGE).locations == []
