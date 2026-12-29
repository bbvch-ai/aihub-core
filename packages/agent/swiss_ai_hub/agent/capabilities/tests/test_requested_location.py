"""A place the user names: the file paths and names a message spells out, and a glob without the date folders that only
repeat the period of the request, so the undated documents are read too (e2e N1 of #2349)."""

from datetime import UTC, date, datetime

import pytest
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    KnowledgeDocumentListing,
    KnowledgeDocumentSummary,
    PathDateRange,
)

from swiss_ai_hub.agent.capabilities.knowledge_documents.requested_location import RequestedLocation

YEAR_2025 = PathDateRange(start=date(2025, 1, 1), end=date(2025, 12, 31))
Q1_2025 = PathDateRange(start=date(2025, 1, 1), end=date(2025, 3, 31))
SINCE_2024 = PathDateRange(start=date(2024, 1, 1))
MESSAGE = "invoice totals 2025"
PATHS = (
    "invoices/acme-undated.pdf",
    "invoices/2024/a.pdf",
    "invoices/2025/b.pdf",
    "invoices/2025/q1/c.pdf",
    "invoices/2025/q2/d.pdf",
    "invoices/2025/acme/e.pdf",
    "invoices/2024/acme/f.pdf",
    "invoices/acme/g.pdf",
    "invoices/2025/03/h.pdf",
    "2025/i.pdf",
    "statements/2025/j.pdf",
    "archive/invoices/2025/k.pdf",
)


def _glob(glob: str, period: PathDateRange = YEAR_2025, message: str = MESSAGE) -> str | None:
    location = RequestedLocation(collection=None, path_glob=glob, path_regex=None)
    return location.without_period_folders(period, message).path_glob


def _listing(*paths: str) -> KnowledgeDocumentListing:
    documents = [
        KnowledgeDocumentSummary(
            id=path,
            collection=BucketNamespacePair(bucket_name="finance", namespace_name="invoices"),
            collection_name="finance/invoices",
            path=path,
            filename=path.rsplit("/", 1)[-1],
            title=path,
            file_type="pdf",
            updated_at=datetime(2025, 1, 1, tzinfo=UTC),
        )
        for path in paths
    ]
    return KnowledgeDocumentListing.from_summaries(documents)


def _matched(glob: str) -> set[str]:
    return {document.path for document in _listing(*PATHS).matching_glob(glob).documents}


@pytest.mark.parametrize(
    ("glob", "period", "widened"),
    [
        ("invoices/2025/**", YEAR_2025, "invoices/**"),
        ("invoices/2025", YEAR_2025, "invoices/**"),
        ("invoices/2025/q1", Q1_2025, "invoices/**"),
        ("invoices/2025/q1/**", Q1_2025, "invoices/**"),
        ("invoices/2025/q1/**", YEAR_2025, "invoices/**"),
        ("invoices/2025/03/**", YEAR_2025, "invoices/**"),
        ("invoices/2025/acme/**", YEAR_2025, "invoices/**/acme/**"),
        ("invoices/2025/*.pdf", YEAR_2025, "invoices/**/*.pdf"),
        ("2025/**", YEAR_2025, "**"),
        ("**/2025/**", YEAR_2025, "**"),
        ("invoices/2025/**", SINCE_2024, "invoices/**"),
    ],
)
def test_a_date_folder_within_the_period_becomes_any_folders(glob: str, period: PathDateRange, widened: str):
    assert _glob(glob, period) == widened


@pytest.mark.parametrize(
    ("glob", "period"),
    [
        ("invoices/2024/**", YEAR_2025),
        ("invoices/2025/**", Q1_2025),
        ("invoices/2025/q2/**", Q1_2025),
        ("invoices/2024/2025/**", YEAR_2025),
        ("invoices-2025/**", YEAR_2025),
        ("invoices/Rechnungen 2025/**", YEAR_2025),
        ("invoices/2025*/**", YEAR_2025),
        ("invoices/{2024,2025}/**", YEAR_2025),
        ("invoices/**", YEAR_2025),
        ("invoices/acme/**", YEAR_2025),
    ],
)
def test_a_folder_outside_or_across_the_period_or_more_than_a_date_stays(glob: str, period: PathDateRange):
    """A 2025 folder with Q1 2025 is wider than the period: the model or the user chose more than the period names,
    and the path filter keeps its Q1 documents and its undated ones anyway."""
    assert _glob(glob, period) == glob


@pytest.mark.parametrize(
    ("glob", "message"),
    [
        ("invoices/2025/**", "invoice totals 2025 from invoices/2025"),
        ("invoices/2025/q1/**", "totals of Q1 2025 in 2025/Q1"),
        ("**/invoices/2025/a.pdf", "the total of invoices/2025/a.pdf"),
    ],
)
def test_a_date_folder_the_message_writes_as_a_path_stays(glob: str, message: str):
    assert _glob(glob, Q1_2025 if "q1" in glob else YEAR_2025, message) == glob


def test_a_regex_is_never_read():
    location = RequestedLocation(collection=None, path_glob=None, path_regex="invoices/2025/")
    both = RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex="acme")

    assert location.without_period_folders(YEAR_2025, MESSAGE) == location
    assert both.without_period_folders(YEAR_2025, MESSAGE) == both


@pytest.mark.parametrize(
    ("glob", "period"),
    [
        ("invoices/2025/**", YEAR_2025),
        ("invoices/2025/q1", Q1_2025),
        ("invoices/2025/q1/**", YEAR_2025),
        ("invoices/2025/acme/**", YEAR_2025),
        ("invoices/2025/03/**", YEAR_2025),
        ("2025/**", YEAR_2025),
        ("**/2025/**", YEAR_2025),
        ("invoices/2025/*.pdf", YEAR_2025),
    ],
)
def test_a_widened_glob_matches_every_path_the_model_s_glob_matched_and_the_undated_ones(
    glob: str, period: PathDateRange
):
    widened = _glob(glob, period)

    assert widened is not None
    assert _matched(glob) <= _matched(widened)
    assert _matched(widened) - _matched(glob)


def test_a_folder_written_with_backslashes_counts_as_written():
    """Review suggestion 2: OneDrive and SMB users write Windows paths."""
    assert _glob("invoices/2025/**", message="invoice totals 2025 from invoices\\2025") == "invoices/2025/**"


@pytest.mark.parametrize("glob", ["invoices/2025*/q1/**", "invoices/{2024,2025}/q1/**", "invoices/2025?/03/**"])
def test_a_pattern_segment_dates_no_folder_below_it(glob: str):
    """Review suggestion 5: a quarter under `2025*` took its year from the pattern and was stripped."""
    assert _glob(glob, Q1_2025) == glob


@pytest.mark.parametrize(
    ("message", "globs"),
    [
        ("List the requirements in alpha/specs/requirements.md.", ["**/alpha/specs/requirements.md"]),
        ("Rows of /invoices/x.pdf and (q1/c.pdf), twice: q1/c.pdf", ["**/invoices/x.pdf", "**/q1/c.pdf"]),
        ("See https://example.com/docs/a.pdf for the format", []),
        ("and/or the 2025 invoices from v1.2/notes", []),
        ("x/.pdf and a/b.verylongext", []),
        ("Columns from [the spec](docs/spec.md) and path=a/b.pdf", ["**/docs/spec.md", "**/a/b.pdf"]),
    ],
    ids=["sentence-end", "punctuation-and-duplicates", "url", "no-extension", "no-stem-or-long-extension", "glued"],
)
def test_the_paths_a_message_spells_out_are_read_word_by_word(message: str, globs: list[str]):
    assert [location.path_glob for location in RequestedLocation.written_in(message)] == globs


@pytest.mark.parametrize(
    ("message", "paths", "globs"),
    [
        ("Rows of report-2024.pdf", ["a/report-2024.pdf", "a/report-2024.docx"], ["**/report-2024.pdf"]),
        ("Rows of inv-12.pdf", ["a/inv-1.pdf"], []),
        ("Rows of a/inv-1.pdf", ["a/inv-1.pdf"], []),
        ("Rows of report [draft].pdf", ["a/report [draft].pdf"], ["**/report [[]draft].pdf"]),
        ("Rows of Rechnung", ["a/Rechnung.pdf"], []),
    ],
    ids=["other-extension", "longer-name", "written-path", "glob-characters", "plain-word"],
)
def test_the_names_a_message_holds_are_the_names_of_documents_in_scope(
    message: str, paths: list[str], globs: list[str]
):
    named = RequestedLocation.named_in(message, paths)

    assert [location.path_glob for location in named] == globs
    assert all(_listing(*paths).matching_glob(glob).documents for glob in globs)


def test_a_message_built_to_make_a_pattern_backtrack_is_read_at_once():
    message = "a/" * 20_000 + "b" * 20_000 + "!"

    assert RequestedLocation.written_in(message) == []
