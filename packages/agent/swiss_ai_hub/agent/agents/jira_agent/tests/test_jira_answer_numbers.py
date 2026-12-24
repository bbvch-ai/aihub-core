"""Numbers of an answer that no tool returned. Everything that only looks like a number is left alone."""

from datetime import date

import pytest

from swiss_ai_hub.agent.agents.jira_agent.jira_answer_numbers import JiraAnswerNumbers

TODAY = date(2026, 8, 14)


def _check(answer: str, *sources: str, grouped: bool = False) -> list[str]:
    return JiraAnswerNumbers.without_source(answer, sources, ["v2.12", "2.6.25", "7"], TODAY, grouped)


@pytest.mark.parametrize(
    ("answer", "source"),
    [
        ("8 tickets", "Total: 8 tickets."),
        ("59 %", "46 of 78 (58.97 %)"),
        ("59.0 % and 59,0 %", "46 of 78 (59.0 %)"),
        ("70 % or 71 %", "55 of 78 (70.5 %)"),
        ("about 0.1 %", "(0.06 %)"),
        ("1,302, 1.302, 1'302, 1’302 and 1\u00a0302", "Total: 1302"),
        ("1302", "Total: 1,302"),
        ("1,234.50 or 1.234,50", "1234.5 points"),
        ("on 01.08.2026 and 2026-08-01", "2026-08-01 10:15"),
        ("today, 14.08.2026", ""),
        ("[ENG-42](https://jira.example.com/browse/ENG-42) and ENG-7", ""),
        ("see https://jira.example.com/issues/99", ""),
        ("in v2.12, 2.12 and 2.6.25", ""),
        ("1. first\n2) second\n  3. third", ""),
        ("Python 3.11.2 on 127.0.0.1", "ENG-9 | Python 3.11.2 on 127.0.0.1"),
        ("PR 8335", "see https://git.example.com/pull/8335/files"),
    ],
)
def test_a_number_with_a_source_is_not_reported(answer: str, source: str):
    assert _check(answer, source) == []


@pytest.mark.parametrize(
    ("answer", "source", "found"),
    [
        ("8 and 6 more, so 14.5", "Total: 8 tickets.", ["6", "14.5"]),
        ("9 tickets", "Total: 8 tickets.", ["9"]),
        ("60 %", "46 of 78 (58.97 %)", ["60"]),
        ("59.1 %", "46 of 78 (59.0 %)", ["59.1"]),
        ("42 tickets", "ENG-42 | Log in", ["42"]),
        ("58.97 %", "59 %", ["58.97"]),
        ("2.6.28", "", ["2.6.28"]),
        ("0 stories", "- Bug: 8", ["0"]),
    ],
)
def test_a_number_without_a_source_is_reported(answer: str, source: str, found: list[str]):
    assert _check(answer, source) == found


def test_zero_has_a_source_after_a_count_in_groups():
    assert _check("0 stories, 3 epics", "- Bug: 8", grouped=True) == ["3"]


def test_every_source_counts():
    assert _check("8 of 12, as in 2019", "Total: 8", "Earlier: 12", "How many since 2019?") == []
