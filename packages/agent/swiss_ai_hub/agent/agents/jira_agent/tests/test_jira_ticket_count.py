"""Every number an answer may need, worked out in code, and the sentences that keep it from being misread."""

import re

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.jira import JiraTicketField, JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_change_filter import JiraChangeFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_changed_tickets import JiraChangedTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_term_place import JiraTermPlace
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_count import JiraTicketCount
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tickets import JiraTickets as T

KNOWN = JiraKnownValues(
    issue_types={"ENG": ["Bug", "Story", "Epic"], "SD": ["Incident"]},
    versions=["1.0", "2.0", "3.0"],
    statuses=T.STATUSES,
)
NO_SHARES = "The condition already selects by status, so these are not shares of all tickets."


def _lines(
    selected: list[JiraTicketOverview] | JiraChangedTickets,
    condition: str = "",
    terms: tuple[str, ...] = (),
    place: JiraTermPlace = JiraTermPlace.TITLE,
    profile_filter: str = "",
    **arguments,
) -> list[str]:
    return JiraTicketCount(
        selected=selected,
        condition=condition,
        profile=JiraProfileFilter.of(profile_filter, T.STATUSES),
        request=JiraCountRequest.from_arguments(**arguments),
        terms=list(terms),
        place=place,
        known=KNOWN,
    ).lines


def _mixed(**values) -> list[JiraTicketOverview]:
    """Two done, one closed, one open."""
    return [
        *T.tickets(2, status=T.DONE, **values),
        *T.tickets(1, first=3, status=T.CLOSED, **values),
        *T.tickets(1, first=4, status=T.TO_DO, **values),
    ]


class TestDoneAndNotDone:
    def test_every_count_says_how_many_are_done(self):
        assert _lines(_mixed()) == ["Total: 4 tickets.", "Done: 3 of 4 (75.0 %). Not done: 1 (25.0 %)."]

    def test_a_status_without_a_category_is_neither(self):
        assert _lines([*_mixed(), T.ticket("ENG-9", status=T.ODD), T.ticket("ENG-10", status=None)])[1] == (
            "Done: 3 of 6 (50.0 %). Not done: 1 (16.7 %). Status unknown: 2."
        )

    @pytest.mark.parametrize("condition", ["status != Done", "NOT (status = Done)", "project = ENG AND status != Done"])
    def test_no_percentages_when_the_condition_names_a_status_and_both_sides_are_there(self, condition: str):
        """On a Jira with "Closed" beside "Done"."""
        tickets = [ticket for ticket in _mixed() if ticket.status != T.DONE]

        assert _lines(tickets, condition) == ["Total: 2 tickets.", f"Done: 1. Not done: 1. {NO_SHARES}"]

    @pytest.mark.parametrize(
        ("condition", "status"),
        [("statusCategory != Done", T.TO_DO), ("NOT (status = Done)", T.TO_DO), ("status = Done", T.DONE)],
    )
    def test_no_line_when_it_would_only_repeat_the_condition(self, condition: str, status):
        assert _lines(T.tickets(3, status=status), condition) == ["Total: 3 tickets."]

    def test_all_on_one_side_is_said_when_the_condition_does_not_say_it(self):
        assert _lines(T.tickets(3, status=T.DONE), "project = ENG")[1].startswith("Done: 3 of 3 (100.0 %).")

    def test_nothing_found(self):
        in_comments = {"terms": ("mypy",), "place": JiraTermPlace.COMMENTS}

        assert _lines([]) == [f"Total: 0 tickets. {JiraTicketCount.NOTHING_MATCHES}"]
        assert _lines([], **in_comments) == [f"Total: 0 tickets. {JiraTermMatch.COMMENTS_FOUND_NONE}"]

    def test_nothing_among_what_the_filter_leaves(self):
        zero = "Total: 0 tickets among those this assistant may see."

        assert _lines([], profile_filter="type = Bug") == [f"{zero} {JiraTicketCount.NOTHING_MATCHES}"]


class TestOneGroup:
    def test_by_project_alone_needs_no_other_field(self):
        tickets = [*T.tickets(3, status=T.DONE), *T.tickets(1, project="SD", status=T.DONE)]

        assert _lines(tickets, group_by="project")[2:] == [
            "Most: ENG (3). Fewest: SD (1).",
            "Tickets per project (for shares call again with share_of):",
            "- ENG: 3",
            "- SD: 1 (2 fewer than the highest)",
        ]

    def test_types_without_tickets_are_named_with_0_but_are_not_the_lowest(self):
        tickets = [
            *T.tickets(2, status=T.DONE, issue_type="Story"),
            *T.tickets(1, first=3, status=T.DONE, issue_type="Epic"),
        ]

        assert _lines(tickets, group_by="type")[2:] == [
            "Most: Story (2). Fewest: Epic (1).",
            "Tickets per type (for shares call again with share_of):",
            "- Story: 2",
            "- Epic: 1 (1 fewer than the highest)",
            "- Bug: 0 (2 fewer than the highest)",
        ]

    def test_open_or_done_lists_all_three(self):
        assert _lines(_mixed(), group_by="open_or_done")[-3:] == [
            "- done: 3",
            "- open: 1 (2 fewer than the highest)",
            "- unknown: 0 (3 fewer than the highest)",
        ]

    def test_every_one_of_a_tie_is_named(self):
        tickets = [
            T.ticket(f"ENG-{n}", status=T.DONE, priority=p) for n, p in enumerate(["High", "High", "Low", "Low"])
        ]

        assert "Most: High, Low (2 each, a tie). Fewest: High, Low (2 each, a tie)." in _lines(
            tickets, group_by="priority"
        )

    def test_tickets_without_a_value_are_no_entry_of_the_list(self):
        tickets = [
            T.ticket("ENG-1", status=T.DONE, fix_versions=["1.0"]),
            T.ticket("ENG-2", status=T.DONE, fix_versions=["1.0", "2.0"]),
            *T.tickets(5, first=3, status=T.DONE, fix_versions=[]),
        ]

        assert _lines(tickets, group_by="fix_version")[2:] == [
            "Without a fix version: 5 tickets.",
            "Most: 1.0 (2). Fewest: 2.0 (1).",
            "Tickets by how many fix versions they have: none 5, exactly one 1, two or more 1. A ticket with several "
            "counts under each.",
            "Tickets per fix_version (for shares call again with share_of):",
            "- 1.0: 2",
            "- 2.0: 1 (1 fewer than the highest)",
        ]

    def test_nobody_has_a_value(self):
        assert _lines(T.tickets(3, status=T.DONE, assignee=None), group_by="assignee")[2:] == [
            "Without an assignee: 3 tickets (all)."
        ]

    def test_one_value_covers_everything(self):
        tickets = T.tickets(3, status=T.DONE, priority="High")

        assert _lines(tickets, group_by="priority")[-1] == "- High: 3 (all, 100 %)"
        assert _lines(tickets, "priority = High", group_by="priority")[-1] == "- High: 3"

    @pytest.mark.parametrize("group", ["status", "open_or_done"])
    @pytest.mark.parametrize(
        ("condition", "status"),
        [
            ("status != Done", T.TO_DO),
            ("statusCategory != Done", T.TO_DO),
            ("NOT (status = Done)", T.TO_DO),
            ("status = Done", T.DONE),
        ],
    )
    def test_never_100_percent_of_what_the_condition_selects_by(self, condition: str, status, group: str):
        assert "100 %" not in "\n".join(_lines(T.tickets(3, status=status), condition, group_by=group))

    def test_left_out_values_are_not_called_missing(self):
        tickets = [
            T.ticket("ENG-1", status=T.DONE, labels=["gh-1", "ui"]),
            T.ticket("ENG-2", status=T.DONE, labels=["GH-2"]),
        ]

        lines = _lines(tickets, group_by="label", leave_out="gh-*")
        assert lines[2:4] == ["Left out of the values: gh-*.", "Without a label other than those left out: 1 ticket."]
        assert "Tickets by how many labels they have, other than those left out: none 1, exactly one 1" in "\n".join(
            lines
        )
        assert lines[-1] == "- ui: 1"

    def test_a_value_is_left_out_as_a_share_would_name_it(self):
        """A version also without its v, a type also when no ticket has it, in capital letters or not."""
        tickets = T.tickets(2, status=T.DONE, fix_versions=["v2.0"], issue_type="Bug")

        lines = _lines(tickets, group_by=["fix_version", "type"], leave_out=["2.0", "epic", "Nonsense"])

        assert "Left out of the values: 2.0, epic." in lines
        assert "Nothing to leave out, as no ticket has it: Nonsense." in lines
        assert "v2.0" not in "\n".join(lines)
        assert "Epic" not in "\n".join(lines)

    def test_the_share_of_the_whole_includes_what_is_left_out(self):
        tickets = [
            *T.tickets(3, status=T.DONE, fix_versions=["1.0"], issue_type="Bug"),
            T.ticket("ENG-9", status=T.DONE, fix_versions=["2.0"], issue_type="Story"),
        ]

        lines = _lines(tickets, share_of="type=Bug", group_by="fix_version", leave_out=["1.0", "Nonsense"])

        assert lines[2:5] == [
            "Left out of the values: 1.0. Only the rows are missing: every total still includes their tickets.",
            "Nothing to leave out, as no ticket has it: Nonsense.",
            "Share of type=Bug in the whole selection: 3 of 4 (75.0 %).",
        ]
        assert "- 1.0" not in "\n".join(lines)

    def test_nothing_is_left_out_of_a_number_without_groups(self):
        note = "Nothing was left out: leave_out is only for the values of a group_by field."

        assert note in _lines(T.tickets(2, status=T.DONE), leave_out="ENG")
        assert note in _lines(T.tickets(2, status=T.DONE, issue_type="Bug"), share_of="type=Bug", leave_out="Epic")

    def test_one_version_name_in_two_projects_is_said(self):
        """1.0 of ENG and 1.0 of SD are two releases."""
        tickets = [
            *T.tickets(2, status=T.DONE, fix_versions=["1.0"], issue_type="Bug"),
            *T.tickets(1, project="SD", status=T.DONE, fix_versions=["1.0", "2.0"], issue_type="Bug"),
        ]
        remark = (
            "Versions of one name in several projects, counted together here: 1.0 (ENG, SD). Group by project too to "
            "tell them apart."
        )

        assert remark in _lines(tickets, group_by="fix_version")
        assert remark in _lines(tickets, group_by=["type", "fix_version"])
        assert remark in _lines(tickets, group_by="fix_version", share_of="type=Bug")
        assert "several projects" not in "\n".join(_lines(tickets, group_by=["fix_version", "project"]))
        assert "several projects" not in "\n".join(_lines(tickets[:2], group_by="fix_version"))

    def test_the_totals_come_before_at_most_100_rows(self):
        tickets = [T.ticket(f"ENG-{n}", status=T.DONE, labels=[f"l{n:03}"]) for n in range(150)]
        lines = _lines([*tickets, T.ticket("ENG-999", status=T.DONE, labels=["l000"])], group_by="label")

        assert [line.split(":")[0] for line in lines[:3]] == ["Total", "Done", "Most"]
        assert sum(line.startswith("- ") for line in lines) == 100
        assert "fewer than" not in "\n".join(lines)
        assert lines[-1] == "50 more values are not shown."


class TestTwoGroups:
    def test_a_table_with_the_tickets_without_a_value_last(self):
        tickets = [
            T.ticket("ENG-1", status=T.DONE, fix_versions=["1.0"], components=["ui"]),
            T.ticket("ENG-2", status=T.DONE, fix_versions=["1.0", "2.0"], components=["ui", "api"]),
            T.ticket("ENG-3", status=T.DONE, fix_versions=["1.0"], components=[]),
            T.ticket("ENG-4", status=T.DONE, fix_versions=[], components=["api"]),
            T.ticket("ENG-5", status=T.DONE, fix_versions=[], components=[]),
        ]

        lines = _lines(tickets, group_by=["fix_version", "component"])
        assert lines[2:5] == [
            "Without a fix version: 2 tickets.",
            "Without a component: 2 tickets.",
            "Most: 1.0 (3). Fewest: 2.0 (1).",
        ]
        assert lines[7:] == [
            "Row totals against the highest (3): 2.0 2 fewer.",
            "Tickets per fix_version (rows) and component (columns):",
            "fix_version | api | ui | no component | all",
            "1.0 | 1 | 2 | 1 | 3",
            "2.0 | 1 | 1 | 0 | 1",
            "no fix version | 1 | 0 | 1 | 2",
            "all | 2 | 2 | 2 | 5",
        ]
        assert "(none)" not in "\n".join(lines)

    def test_150_rows_by_45_columns(self):
        tickets = [
            T.ticket(f"ENG-{n}", status=T.DONE, labels=[f"l{n:03}"], components=[f"c{n % 45:02}"]) for n in range(150)
        ]

        lines = _lines(tickets, group_by=["label", "component"])
        table = [line for line in lines if " | " in line]
        assert (len(table), {line.count(" | ") for line in table}) == (102, {41})
        assert table[-1].startswith("all | 4 | 4") and table[-1].endswith("| 150")
        assert lines[-2:] == ["5 more columns are not shown.", "50 more values are not shown."]

    def test_types_without_tickets_are_a_column_of_zeros(self):
        tickets = T.tickets(2, status=T.DONE, issue_type="Bug")

        assert _lines(tickets, group_by=["status", "type"])[-3:] == [
            "status | Bug | Epic | Story | all",
            "Done | 2 | 0 | 0 | 2",
            "all | 2 | 0 | 0 | 2",
        ]


class TestShares:
    def test_in_the_whole_and_within_each_value(self):
        tickets = [
            T.ticket("ENG-1", status=T.DONE, issue_type="Bug", fix_versions=["1.0"]),
            T.ticket("ENG-2", status=T.DONE, issue_type="Story", fix_versions=["1.0"]),
            T.ticket("ENG-3", status=T.DONE, issue_type="Story", fix_versions=["2.0"]),
            T.ticket("ENG-4", status=T.DONE, issue_type="Bug", fix_versions=[]),
        ]

        lines = _lines(tickets, share_of="type = 'bug'", group_by="fix version")
        assert lines[2:5] == [
            "Share of type=Bug in the whole selection: 2 of 4 (50.0 %).",
            "Without a fix version: 1 of 1 (100.0 %).",
            "Highest share: 1.0 (50.0 %).",
        ]
        assert lines[5] == "Lowest share: 2.0 (0.0 %)."
        assert lines[-3:] == [
            "Share of type=Bug within each fix_version:",
            "- 1.0: 1 of 2 (50.0 %)",
            "- 2.0: 0 of 1 (0.0 %)",
        ]

    def test_nothing_is_the_highest_when_every_named_value_has_0(self):
        """Gemma named "(none)" as the release with the highest share of open tickets."""
        tickets = [
            T.ticket("ENG-1", status=T.DONE, fix_versions=["1.0"]),
            T.ticket("ENG-2", status=T.DONE, fix_versions=["2.0"]),
            *T.tickets(3, first=3, status=T.TO_DO, fix_versions=[]),
        ]

        lines = _lines(tickets, share_of="open_or_done=open", group_by="fix_version")
        assert "Without a fix version: 3 of 3 (100.0 %)." in lines
        assert "Every fix version has 0 %." in lines
        assert not re.search("[Hh]ighest|[Ll]owest|none is", "\n".join(lines))

    @pytest.mark.parametrize(
        ("share_of", "line"),
        [
            ("type=Epic", "Share of type=Epic in the whole selection: 0 of 4 (0.0 %)."),
            ("fix_version=3.0", "Share of fix_version=3.0 in the whole selection: 0 of 4 (0.0 %)."),
            ("open_or_done=closed", "Share of open_or_done=done in the whole selection: 3 of 4 (75.0 %)."),
        ],
    )
    def test_0_percent_for_a_value_jira_knows(self, share_of: str, line: str):
        assert _lines(_mixed(issue_type="Bug", fix_versions=["1.0"]), share_of=share_of)[-1] == line

    @pytest.mark.parametrize(
        ("share_of", "message"),
        [
            (
                "status=Open",
                "no ticket here has status Open. Values of status in this selection: Closed, Done, To Do. For",
            ),
            ("status=In Progress", "use share_of open_or_done=open or open_or_done=done"),
            ("fix_version=9.9", "Values of fix_version in this selection: 1.0."),
            ("priority=High", "Values of priority in this selection: (none)."),
        ],
    )
    def test_no_share_of_a_value_nobody_has(self, share_of: str, message: str):
        with pytest.raises(JiraCallRefusedError, match=re.escape(message)) as refused:
            _lines(_mixed(fix_versions=["1.0"], priority=None), share_of=share_of)
        assert refused.value.reason is RefusalReason.UNKNOWN_VALUE

    @pytest.mark.parametrize(
        ("condition", "share_of", "field"),
        [
            ("type = Bug", "type=Bug", "type"),
            ("status = Done", "status=Done", "status"),
            ("status != Done", "open_or_done=open", "open_or_done"),
            ("statusCategory != Done", "open_or_done=open", "open_or_done"),
            ("NOT (status = Done)", "open_or_done=open", "open_or_done"),
            ("status = Done", "open_or_done=done", "open_or_done"),
        ],
    )
    def test_a_share_of_a_part_is_refused_before_the_search(self, condition: str, share_of: str, field: str):
        request = JiraCountRequest.from_arguments(share_of=share_of)

        with pytest.raises(JiraCallRefusedError, match=f"the condition itself selects by {field}, so"):
            request.refuse_share_of_a_part(condition, JiraProfileFilter())
        with pytest.raises(JiraCallRefusedError, match="No share is given"):
            _lines(_mixed(issue_type="Bug"), condition, share_of=share_of)

    def test_one_status_within_the_open_tickets_is_labelled(self):
        tickets = [*T.tickets(3, status=T.TO_DO), *T.tickets(1, first=4, status=T.IN_PROGRESS)]

        assert _lines(tickets, "statusCategory != Done", share_of="status=In Progress")[-1] == (
            "Share of status=In Progress in the whole selection, within the open tickets only: 1 of 4 (25.0 %)."
        )
        assert (
            ", within the tickets this condition selects only: 2 of 4"
            in (_lines(_mixed(), 'statusCategory in (Done, "To Do")', share_of="status=Done")[-1])
        )

    @pytest.mark.parametrize(
        ("arguments", "message"),
        [
            ({"share_of": "status != Done"}, "For all tickets that are not done, use open_or_done=open."),
            ({"share_of": "type != Bug"}, "it cannot leave a value out with !=. Nothing was counted."),
            ({"share_of": "Bug"}, "share_of is one field=value"),
            ({"share_of": "=Bug"}, "share_of is one field=value"),
            ({"share_of": ["type=Bug", "type=Epic"]}, "share_of is one field=value"),
            ({"share_of": "type=Bug", "group_by": ["status", "label"]}, "at most one group_by field"),
            (
                {"share_of": "type=Bug", "words_in": JiraTermPlace.COMMENTS},
                "a share cannot be given for words in comments, since Jira's search there is approximate",
            ),
        ],
    )
    def test_a_share_that_cannot_be_asked_for(self, arguments: dict, message: str):
        with pytest.raises(JiraCallRefusedError, match=re.escape(message)):
            JiraCountRequest.from_arguments(**arguments)

    def test_only_status_gets_the_advice_on_open_tickets(self):
        with pytest.raises(JiraCallRefusedError) as refused:
            JiraCountRequest.from_arguments(share_of="type != Done")
        assert "open_or_done" not in str(refused.value)


class TestWithWords:
    TICKETS = [
        T.ticket("ENG-1", status=T.DONE, issue_type="Bug", summary="mypy fails"),
        T.ticket("ENG-2", status=T.TO_DO, issue_type="Story", summary="Mypy plugin"),
        T.ticket("ENG-3", status=T.DONE, issue_type="Bug", summary="Log in"),
    ]

    def _lines(self, term: str, condition: str = "", **arguments) -> list[str]:
        return _lines(self.TICKETS, condition, terms=(term,), **arguments)

    def test_done_and_not_done_are_about_the_tickets_with_the_words(self):
        assert self._lines("mypy") == [
            "Total: 3 tickets.",
            "With at least one of the words in the title: 2 of 3 (66.7 %). With none of them: 1.",
            "- mypy: 2 tickets (words matched: Mypy 1, mypy 1)",
            "Done: 1 of 2 (50.0 %). Not done: 1 (50.0 %). This counts only the tickets with at least one of the "
            "words, not the whole selection.",
        ]

    def test_shares_and_groups_too_and_the_result_says_so(self):
        lines = self._lines("mypy", share_of="type=Bug")
        assert lines[-2:] == [
            "The numbers below are about the 2 tickets with at least one of the words.",
            "Share of type=Bug in the whole selection: 1 of 2 (50.0 %).",
        ]
        assert "- Bug: 1" in self._lines("mypy", group_by="type")

    def test_no_ticket_has_the_words(self):
        assert self._lines("ruff", group_by="type")[1:] == [
            "With at least one of the words in the title: 0 of 3 (0.0 %). With none of them: 3.",
            "- ruff: 0 tickets",
            "The numbers below are about the 0 tickets with at least one of the words.",
        ]

    def test_in_comments_the_total_means_matching_tickets(self):
        assert _lines(self.TICKETS, terms=("mypy",), place=JiraTermPlace.COMMENTS)[0] == "Total: 3 tickets matching."


class TestSelectedByChange:
    TICKETS = [
        T.ticket(
            "ENG-1",
            [
                T.entry("2026-08-02T10:00", T.JAN, T.moved(T.TO_DO, T.DONE)),
                T.entry("2026-08-01T10:00", T.ANNA_MEIER, T.moved(T.IN_PROGRESS, T.DONE)),
            ],
            status=T.DONE,
            issue_type="Bug",
        ),
        T.ticket(
            "ENG-2",
            [T.entry("2026-08-01T10:00", T.JAN, T.moved(T.TO_DO, T.DONE))],
            status=T.TO_DO,
            issue_type="Story",
        ),
        T.ticket(
            "ENG-3", [T.entry("2026-08-01T10:00", None, T.moved(T.TO_DO, T.DONE))], status=T.DONE, issue_type="Bug"
        ),
        T.ticket("ENG-4", [], status=T.TO_DO, issue_type="Bug"),
    ]

    def _lines(
        self, tickets: list[JiraTicketOverview] | None = None, person: str | None = None, **arguments
    ) -> list[str]:
        tickets = self.TICKETS if tickets is None else tickets
        changed = JiraChangeFilter.from_arguments("status=Done", changed_by=person).applied_to(tickets, KNOWN)
        return [line for found in changed for line in _lines(found, **arguments)]

    def test_words_are_looked_for_among_the_tickets_with_the_change(self):
        """ENG-4 has the word too, but nobody closed it."""
        closed = [T.entry("2026-08-01T10:00", T.JAN, T.moved(T.TO_DO, T.DONE))]
        tickets = [
            T.ticket("ENG-1", closed, status=T.DONE, summary="mypy fails"),
            T.ticket("ENG-2", closed, status=T.DONE, summary="Log in"),
            T.ticket("ENG-4", [], status=T.TO_DO, summary="mypy too"),
        ]

        assert self._lines(tickets, terms=("mypy",))[1:4] == [
            "Everything below is about these 2 tickets.",
            "With at least one of the words in the title: 1 of 2 (50.0 %). With none of them: 1.",
            "- mypy: 1 ticket (words matched: mypy 1)",
        ]

    def test_the_total_says_that_it_is_about_a_change(self):
        assert self._lines() == [
            "Total: 3 of 4 tickets have such a change. Today 2 of them are done and 1 is not.",
        ]

    def test_by_who_made_it_a_ticket_counts_under_each(self):
        assert self._lines(group_by="changed_by")[1:] == [
            "Everything below is about these 3 tickets.",
            "Without a named author of the change: 1 ticket.",
            "Most: Jan Bär (2). Fewest: Anna Meier (1).",
            "A ticket changed by several people counts under each.",
            "Tickets per changed_by (for shares call again with share_of):",
            "- Jan Bär: 2",
            "- Anna Meier: 1 (1 fewer than the highest)",
        ]

    def test_with_a_share_and_a_person(self):
        assert self._lines(person="Jan", share_of="type=Bug") == [
            "Total: 2 of 4 tickets have such a change, made by Jan Bär. Today 1 of them is done and 1 is not.",
            "Everything below is about these 2 tickets.",
            "Share of type=Bug in the whole selection: 1 of 2 (50.0 %).",
        ]

    def test_nobody_of_that_name(self):
        [line] = self._lines(person="Zoe", group_by="type")
        assert line.startswith("Total: 0 tickets. Nobody whose name matches 'Zoe'")

    def test_nothing_selected_at_all_is_said_as_without_a_change(self):
        assert self._lines(tickets=[], person="Jan") == [f"Total: 0 tickets. {JiraTicketCount.NOTHING_MATCHES}"]


class TestFixedFilterOfTheProfile:
    """The user does not know it, and the model cannot leave it out."""

    FILTERS = pytest.mark.parametrize("profile_filter", ["status != Done", 'status in ("To Do", Done)'])
    REMARK = "The fixed filter of this profile already selects by status, so these are not shares of all tickets."

    @FILTERS
    def test_no_percentages_and_the_filter_is_named(self, profile_filter: str):
        assert _lines(T.tickets(4, status=T.TO_DO), "project = ENG", profile_filter=profile_filter) == [
            "Total: 4 tickets.",
            f"Done: 0. Not done: 4. {self.REMARK}",
        ]

    @FILTERS
    @pytest.mark.parametrize("condition", ["", "status = Done"])
    def test_a_share_of_done_is_refused_before_the_search(self, profile_filter: str, condition: str):
        request = JiraCountRequest.from_arguments(share_of="open_or_done=done")

        with pytest.raises(
            JiraCallRefusedError, match="the fixed filter of this profile itself selects by open_or_done"
        ):
            request.refuse_share_of_a_part(condition, JiraProfileFilter.of(profile_filter, T.STATUSES))
        with pytest.raises(JiraCallRefusedError, match="Tell the user so"):
            _lines(T.tickets(1, status=T.TO_DO), condition, profile_filter=profile_filter, share_of="open_or_done=done")

    def test_the_share_of_one_status_is_labelled(self):
        assert (
            ", within the tickets this profile selects only: 2 of 4"
            in (_lines(_mixed(), profile_filter='statusCategory in (Done, "To Do")', share_of="status=Done")[-1])
        )

    @pytest.mark.parametrize(
        ("profile_filter", "share_of", "field"),
        [
            ("type = Bug", "type=Bug", "type"),
            ('status in (Done, "To Do")', "status=Done", "status"),
            ("fixVersion = 1.0 AND type = Bug", "fix_version=1.0", "fix_version"),
        ],
    )
    def test_a_share_by_any_field_of_the_filter_is_refused(self, profile_filter: str, share_of: str, field: str):
        request = JiraCountRequest.from_arguments(share_of=share_of)

        with pytest.raises(JiraCallRefusedError, match=f"filter of this profile itself selects by {field}, so"):
            request.refuse_share_of_a_part("project = ENG", JiraProfileFilter.of(profile_filter, T.STATUSES))

    @pytest.mark.parametrize(
        ("profile_filter", "share_of"),
        [
            ("type != Epic", "type=Bug"),
            ("issuetype not in subTaskIssueTypes()", "type=Bug"),
            ("labels != internal", "label=ui"),
        ],
    )
    def test_a_filter_that_only_leaves_values_out_allows_the_share(self, profile_filter: str, share_of: str):
        """The same three filters pass the check before the search."""
        tickets = [
            *T.tickets(1, status=T.DONE, issue_type="Bug", labels=["ui"]),
            *T.tickets(3, first=2, status=T.DONE, issue_type="Task", labels=[]),
        ]

        assert _lines(tickets, profile_filter=profile_filter, share_of=share_of)[-1] == (
            f"Share of {share_of} in the whole selection, within the tickets this profile selects only: "
            "1 of 4 (25.0 %)."
        )

    def test_all_in_one_group_is_no_100_percent(self):
        lines = _lines(T.tickets(3, status=T.TO_DO), profile_filter="status != Done", group_by="open_or_done")
        assert "%" not in "\n".join(lines)
        bugs = _lines(T.tickets(3, status=T.DONE, issue_type="Bug"), profile_filter="type = Bug", group_by="type")
        assert "- Bug: 3" in bugs

    def test_a_filter_on_anything_else_changes_nothing(self):
        assert _lines(_mixed(), profile_filter="type = Bug") == _lines(_mixed())


class TestAProfileThatSeesOneSide:
    """Every number of done tickets would be true and would mislead."""

    SENTENCE = "Only {} tickets are visible to this profile, so no share of done can be given."
    SIDES = pytest.mark.parametrize(
        ("profile_filter", "side"),
        [("statusCategory = Done", "finished"), ("statusCategory != Done", "open"), ("resolution = Fixed", "resolved")],
    )

    @SIDES
    @pytest.mark.parametrize("condition", ["", "statusCategory = Done"])
    def test_a_sentence_stands_where_the_numbers_would(self, profile_filter: str, side: str, condition: str):
        lines = _lines(T.tickets(3, status=T.DONE), condition, profile_filter=profile_filter)

        assert lines == ["Total: 3 tickets.", self.SENTENCE.format(side)]

    @SIDES
    def test_with_words(self, profile_filter: str, side: str):
        tickets = [*T.tickets(2, status=T.DONE, summary="Login", description=""), *T.tickets(1, first=3, status=T.DONE)]

        lines = _lines(tickets[:2], terms=("login",), profile_filter=profile_filter)

        assert lines[-1] == self.SENTENCE.format(side)

    @SIDES
    def test_per_epic(self, profile_filter: str, side: str):
        lines = _lines(TestByEpic.TICKETS, group_by="epic", profile_filter=profile_filter)

        why = "resolution" if side == "resolved" else "status"
        assert f"The fixed filter of this profile selects by {why}, so this is not the progress of the epic." in lines
        assert "done" not in "\n".join(lines).replace("share of done", "")

    @pytest.mark.parametrize(
        ("profile_filter", "arguments", "seen"),
        [
            ("status = Done", {"group_by": "open_or_done"}, "finished tickets"),
            ("resolution is EMPTY", {"share_of": "open_or_done=open"}, "unresolved tickets"),
            ("statusCategory = Done", {"share_of": "status=Done"}, "finished tickets"),
            ("statusCategory != Done", {"share_of": "status=Done"}, "open tickets"),
            ("resolution is not EMPTY", {"share_of": "status=Done", "group_by": "type"}, "resolved tickets"),
            ("statusCategory = Done", {"share_of": "type=Bug", "group_by": "open_or_done"}, "finished tickets"),
            ("status = Done", {"group_by": ["type", "status"]}, "tickets with the status Done"),
            ("status = Done", {"share_of": "status=Done"}, "finished tickets"),
        ],
    )
    def test_what_is_the_same_for_every_ticket_is_refused(self, profile_filter: str, arguments: dict, seen: str):
        request = JiraCountRequest.from_arguments(**arguments)

        with pytest.raises(JiraCallRefusedError, match=f"only {seen} are visible to this profile") as refused:
            request.refuse_what_the_profile_settles(JiraProfileFilter.of(profile_filter, T.STATUSES))
        assert "share_of" not in str(refused.value)

    @pytest.mark.parametrize(
        "profile_filter", ["statusCategory = Done", 'status in (Done, "Won\'t do")', "resolution = Fixed"]
    )
    def test_how_many_have_each_finished_status_stays_a_question(self, profile_filter: str):
        """Without a share, and without the advice to ask for one."""
        request = JiraCountRequest.from_arguments(group_by="status")
        request.refuse_what_the_profile_settles(JiraProfileFilter.of(profile_filter, T.STATUSES))
        tickets = T.tickets(3, status=T.DONE)

        alone = _lines(tickets, profile_filter=profile_filter, group_by="status")
        two = _lines([*tickets, T.ticket("ENG-9", status=T.WONT_DO)], profile_filter=profile_filter, group_by="status")

        assert alone[-2:] == ["Tickets per status:", "- Done: 3"]
        assert two[-2:] == ["- Done: 3", "- Won't do: 1 (2 fewer than the highest)"]
        of_type = _lines(T.tickets(3, status=T.DONE, issue_type="Bug"), profile_filter=profile_filter, group_by="type")
        assert "Tickets per type (for shares call again with share_of):" in of_type

    @pytest.mark.parametrize("profile_filter", ["statusCategory = Done", "resolution is not EMPTY"])
    def test_one_resolution_is_no_finding(self, profile_filter: str):
        tickets = T.tickets(3, status=T.DONE, resolution="Fixed", issue_type="Bug")

        grouped = _lines(tickets, profile_filter=profile_filter, group_by="resolution")
        shared = _lines(tickets, profile_filter=profile_filter, group_by="type", share_of="resolution=Fixed")

        side = "finished" if "statusCategory" in profile_filter else "resolved"
        assert grouped[-3:] == [
            f"Give no percentage: this profile sees only {side} tickets, and all found have the resolution Fixed, so a "
            "percentage would mislead. If the user wants one, tell them so.",
            "Tickets per resolution:",
            "- Fixed: 3",
        ]
        assert shared[-1].endswith(
            "and all found have the resolution Fixed, so a percentage would mislead. Tell the user so."
        )
        assert "%" not in "\n".join([*grouped, *shared])

    def test_no_resolution_at_all_neither(self):
        tickets = T.tickets(2, status=T.TO_DO, resolution=None)

        lines = _lines(tickets, profile_filter="statusCategory != Done", group_by="resolution")

        assert lines[-2:] == [
            "Give no percentage: this profile sees only open tickets, and none found has a resolution, so a percentage "
            "would mislead. If the user wants one, tell them so.",
            "Without a resolution: 2 tickets.",
        ]

    def test_a_table_with_one_resolution_says_so_too(self):
        tickets = T.tickets(3, status=T.DONE, resolution="Fixed", issue_type="Bug")

        rows = _lines(tickets, profile_filter="statusCategory = Done", group_by=["type", "resolution"])

        assert sum(row.startswith("Give no percentage: ") for row in rows) == 1

    def test_a_resolution_left_out_was_found_all_the_same(self):
        tickets = [*T.tickets(3, status=T.DONE, resolution="Fixed"), T.ticket("ENG-9", status=T.DONE, resolution="Dup")]

        rows = _lines(tickets, profile_filter="statusCategory = Done", group_by="resolution", leave_out="Dup")

        assert "Give no percentage" not in "\n".join(rows)

    def test_several_resolutions_have_shares(self):
        tickets = [*T.tickets(3, status=T.DONE, resolution="Fixed"), T.ticket("ENG-9", status=T.DONE, resolution="Dup")]

        share = _lines(tickets, profile_filter="statusCategory = Done", share_of="resolution=Fixed")[-1]
        rows = _lines(tickets, profile_filter="statusCategory = Done", group_by="resolution")

        assert share == "Share of resolution=Fixed in the whole selection: 3 of 4 (75.0 %)."
        assert "Tickets per resolution (for shares call again with share_of):" in rows
        assert "Give no percentage" not in "\n".join(rows)

    def test_a_profile_that_sees_both_is_not_refused(self):
        for profile_filter in ("", "type = Bug", "status != Done"):
            request = JiraCountRequest.from_arguments(group_by=["open_or_done", "status"])
            request.refuse_what_the_profile_settles(JiraProfileFilter.of(profile_filter, T.STATUSES))


class TestByEpic:
    CHECKOUT, SEARCH = T.parent("ENG-1", "Checkout", level=1), T.parent("OPS-2", "Search", level=1, here=False)
    TICKETS = [
        *T.tickets(2, status=T.DONE, issue_type="Story", parent=CHECKOUT),
        *T.tickets(1, first=3, status=T.TO_DO, issue_type="Bug", parent=CHECKOUT),
        T.ticket("ENG-4", status=T.ODD, issue_type="Story", parent=SEARCH),
        *T.tickets(2, first=5, status=T.TO_DO, issue_type="Sub-task", parent=T.parent("ENG-3", "Pay", level=0)),
        T.ticket("ENG-1", status=T.TO_DO, issue_type="Epic", parent=None),
    ]
    WITHOUT = "Without an epic that Jira shows this account: 3 tickets (2 Sub-task, 1 Epic)."

    @pytest.mark.parametrize("fields", [["epic", "status"], ["status", "epic"], ["epic", "type"]])
    def test_what_has_no_epic_is_told_beside_a_second_field_too(self, fields: list[str]):
        assert self.WITHOUT in _lines(self.TICKETS, group_by=fields)

    def test_the_types_stand_only_with_the_epic(self):
        lines = _lines(
            [T.ticket("ENG-1", status=T.DONE, issue_type="Bug", parent=None, labels=[])], group_by=["label", "epic"]
        )

        assert "Without a label: 1 ticket (all)." in lines
        assert "Without an epic that Jira shows this account: 1 ticket (1 Bug) (all)." in lines

    NOT_COUNTED = "Sub-tasks, and tickets of projects this assistant cannot read, are not counted with the epic."

    def test_each_epic_has_its_done_and_not_done(self):
        assert _lines(self.TICKETS, group_by="epic")[2:] == [
            self.WITHOUT,
            "Most: ENG-1 Checkout (3). Fewest: OPS-2 Search (1).",
            self.NOT_COUNTED,
            "Tickets per epic (for shares call again with share_of):",
            "- ENG-1 Checkout: 3 tickets, 2 done, 1 not done",
            "- OPS-2 Search: 1 ticket, 0 done, 0 not done, 1 with an unknown status",
        ]

    @pytest.mark.parametrize(
        ("selections", "who"),
        [
            ({"condition": "statusCategory != Done"}, "condition"),
            ({"profile_filter": "status != Closed"}, "fixed filter of this profile"),
        ],
    )
    def test_a_selection_by_status_shows_no_progress(self, selections: dict[str, str], who: str):
        lines = _lines(self.TICKETS, group_by="epic", **selections)

        assert f"The {who} selects by status, so this is not the progress of the epic." in lines
        assert lines[-2:] == ["- ENG-1 Checkout: 3", "- OPS-2 Search: 1 (2 fewer than the highest)"]

    def test_in_a_table_and_within_a_share(self):
        table = _lines(self.TICKETS, group_by=["epic", "type"])
        assert table[-2:] == ["no epic that Jira shows this account | 0 | 2 | 0 | 1 | 3", "all | 3 | 2 | 1 | 1 | 7"]
        shares = _lines(self.TICKETS, group_by="epic", share_of="open_or_done=done")
        assert "- ENG-1 Checkout: 2 of 3 (66.7 %)" in shares
        assert self.NOT_COUNTED in shares


def test_only_the_fields_a_count_needs_are_loaded():
    def loads(**arguments) -> list[JiraTicketField]:
        return JiraCountRequest.from_arguments(**arguments).ticket_fields

    assert loads() == [JiraTicketField.STATUS]
    assert loads(group_by=["project", "changed_by"]) == [JiraTicketField.STATUS]
    assert loads(group_by="fix version", share_of="type=Bug") == [
        JiraTicketField.STATUS,
        JiraTicketField.FIX_VERSIONS,
        JiraTicketField.ISSUE_TYPE,
    ]
    assert JiraCountRequest.from_arguments(group_by="changed_by").asks_who_changed
    assert JiraCountRequest.from_arguments(share_of="status=Done").asked_status == "Done"
    assert JiraCountRequest.from_arguments(share_of="type=Bug").asked_status is None
    assert loads(group_by="epic") == [JiraTicketField.STATUS, JiraTicketField.PARENT, JiraTicketField.ISSUE_TYPE]
