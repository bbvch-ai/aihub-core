"""One page of tickets: the columns, the order, both groups of a word search and what does not fit."""

from typing import Any

from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_change_filter import JiraChangeFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_changed_tickets import JiraChangedTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_term_place import JiraTermPlace
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_count import JiraTicketCount
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_list import JiraTicketList
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tickets import JiraTickets as T

KNOWN = JiraKnownValues(issue_types={"ENG": ["Bug"]}, versions=[], statuses=T.STATUSES)


def _ticket(key: str, title: str, created: str | None = "2026-08-01T09:30", **more: Any) -> JiraTicketOverview:
    ticket = T.ticket(
        key, summary=title, issue_type="Bug", status=T.DONE, created=T.at(created) if created else None, **more
    )
    return ticket.model_copy(update={"url": f"https://jira.example.com/browse/{key}"})


TICKETS = [
    _ticket("ENG-1", "mypy | fails\nagain"),
    _ticket("ENG-2", "Log in", created=None),
    _ticket("ENG-3", "Mypy plugin", created="2026-08-03T23:10"),
]


def _lines(selected: list[JiraTicketOverview] | JiraChangedTickets = TICKETS, **values: Any) -> list[str]:
    settings = {
        "condition": "",
        "profile": JiraProfileFilter(),
        "columns": [],
        "sort": None,
        "oldest_first": False,
        "page": 1,
        "terms": [],
        "place": JiraTermPlace.TITLE,
        "time_zone": "Europe/Zurich",
        "room": 1000,
        "counter": str.split,
    }
    return JiraTicketList(selected=selected, **(settings | values)).lines


def test_four_columns_by_default():
    assert _lines() == [
        "Total: 3 tickets match.",
        "Link of a ticket: https://jira.example.com/browse/<key>",
        "key | title | type | status (open or done)",
        "ENG-1 | mypy | fails again | Bug | Done (done)",
        "ENG-2 | Log in | Bug | Done (done)",
        "ENG-3 | Mypy plugin | Bug | Done (done)",
    ]


def test_sorted_by_a_date_with_tickets_without_it_last():
    created = {"sort": JiraFieldName.CREATED, "columns": [JiraFieldName.CREATED]}

    newest = _lines(**created)
    assert newest[1:3] == [
        "Sorted by created, latest first; tickets without this date come last.",
        "Times are in the time zone Europe/Zurich.",
    ]
    assert newest[-3:] == [
        "ENG-3 | Mypy plugin | Bug | Done (done) | 2026-08-03 23:10",
        "ENG-1 | mypy | fails again | Bug | Done (done) | 2026-08-01 09:30",
        "ENG-2 | Log in | Bug | Done (done) | -",
    ]
    oldest = _lines(**created, oldest_first=True)
    assert [line[:5] for line in oldest[-3:]] == ["ENG-1", "ENG-3", "ENG-2"]


def test_the_backlog_order_stays_as_jira_gave_it():
    lines = _lines([TICKETS[2], TICKETS[0], TICKETS[1]], sort=JiraFieldName.RANK, oldest_first=True)

    assert lines[1] == "In backlog order, highest first."
    assert [line[:5] for line in lines[-3:]] == ["ENG-3", "ENG-1", "ENG-2"]


def test_words_split_the_list_in_two():
    lines = _lines(terms=["mypy"], sort=JiraFieldName.CREATED, columns=[JiraFieldName.CREATED])

    assert "- mypy: 2 tickets (words matched: Mypy 1, mypy 1)" in lines
    assert lines[-5] == "With at least one of the words (2):"
    assert lines[-4].startswith("ENG-3")
    assert lines[-2:] == ["With none of the words (1):", "ENG-2 | Log in | Bug | Done (done) | -"]


def test_rows_that_do_not_fit_are_on_the_next_page():
    assert _lines(room=22)[-3:] == [
        "Rows 1 to 2 of 3. Page 2 shows the next ones.",
        "ENG-1 | mypy | fails again | Bug | Done (done)",
        "ENG-2 | Log in | Bug | Done (done)",
    ]
    assert _lines(room=22, page=2)[-2:] == ["Rows 3 to 3 of 3.", "ENG-3 | Mypy plugin | Bug | Done (done)"]
    assert _lines(room=22, page=5)[-1] == "There is no page 5; the last one is 2."
    assert len(_lines(room=1)) == 5


def test_nothing_found():
    in_comments = {"terms": ["mypy"], "place": JiraTermPlace.COMMENTS}

    assert _lines([]) == [f"Total: 0 tickets. {JiraTicketCount.NOTHING_MATCHES}"]
    assert _lines([], **in_comments) == [f"Total: 0 tickets. {JiraTermMatch.COMMENTS_FOUND_NONE}"]


class TestWithAChange:
    TICKETS = [
        _ticket("ENG-1", "Pay", history=[T.entry("2026-08-01T10:00", T.JAN, T.moved(T.TO_DO, T.DONE))]),
        _ticket("ENG-2", "Log in", history=[T.entry("2026-08-02T10:00", None, T.moved(T.TO_DO, T.DONE))]),
        _ticket("ENG-3", "Search", history=[]),
    ]

    def _changed(self, tickets: list[JiraTicketOverview], **who: str) -> JiraChangedTickets:
        [found] = JiraChangeFilter.from_arguments("closed", **who).applied_to(tickets, KNOWN)
        return found

    def test_the_latest_change_is_shown_and_the_newest_comes_first(self):
        assert _lines(self._changed(self.TICKETS)) == [
            "Total: 2 of 3 tickets have such a change. Today 2 of them are done and 0 are not.",
            "Sorted by the change, latest first. Times of the changes are in the time zone Europe/Zurich.",
            "Link of a ticket: https://jira.example.com/browse/<key>",
            "key | title | type | status (open or done) | latest such change",
            "ENG-2 | Log in | Bug | Done (done) | 2026-08-02 10:00 unknown: status: To Do → Done",
            "ENG-1 | Pay | Bug | Done (done) | 2026-08-01 10:00 Jan Bär: status: To Do → Done",
        ]

    def test_the_backlog_order_wins_over_the_change(self):
        lines = _lines(self._changed(self.TICKETS), sort=JiraFieldName.RANK)
        assert lines[1:3] == [
            "In backlog order, highest first.",
            "Times of the changes are in the time zone Europe/Zurich.",
        ]
        assert lines[-2].startswith("ENG-1")

    def test_nobody_and_nothing(self):
        assert len(_lines(self._changed(self.TICKETS, changed_by="Zoe"))) == 1
        assert _lines(self._changed([])) == [f"Total: 0 tickets. {JiraTicketCount.NOTHING_MATCHES}"]
