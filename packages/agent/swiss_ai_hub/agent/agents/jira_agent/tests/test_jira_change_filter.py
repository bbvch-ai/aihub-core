"""Selecting tickets by a past change. Person, field, new value and day must fit one and the same change."""

import re

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.jira import JiraPerson, JiraStatus, JiraTicketField, JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_change_filter import JiraChangeFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_changed_tickets import JiraChangedTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tickets import JiraTickets as T

DELETED = JiraStatus(id="99", name="Old")
KNOWN = JiraKnownValues(issue_types={"ENG": ["Bug", "Task"]}, versions=["v2.12", "v2.13"], statuses=T.STATUSES)


def _tickets() -> list[JiraTicketOverview]:
    return [
        T.ticket("ENG-1", [T.entry("2026-07-31T23:30", T.ANNA_MEIER, T.moved(T.TO_DO, T.DONE))], status=T.DONE),
        T.ticket(
            "ENG-2", [T.entry("2026-08-01T00:10", T.ANNA_KELLER, T.moved(T.IN_PROGRESS, T.CLOSED))], status=T.CLOSED
        ),
        T.ticket(
            "ENG-3",
            [
                T.entry("2026-08-03T10:00", T.ANNA_KELLER, T.moved(T.DONE, T.TO_DO)),
                T.entry("2026-08-02T10:00", T.JAN, T.moved(T.TO_DO, T.DONE)),
            ],
            status=T.TO_DO,
        ),
        T.ticket(
            "ENG-4",
            [
                T.entry("2026-08-02T10:00", T.JAN, T.moved(T.DONE, T.CLOSED)),
                T.entry("2026-08-01T10:00", T.JAN, T.moved(DELETED, T.TO_DO)),
            ],
            status=T.CLOSED,
        ),
        T.ticket(
            "ENG-5",
            [T.entry("2026-08-02T10:00", T.JANA, T.change("fixVersions", "", "v2.12"), T.change("Link", "", "PZ-1"))],
            status=T.IN_PROGRESS,
        ),
        T.ticket("ENG-6", [T.entry("2026-08-02T10:00", T.JANA, T.change("Comment", "a", "b"))], status=T.TO_DO),
        T.ticket("ENG-7", [], status=T.TO_DO),
    ]


def _run(change: str, **arguments: str) -> list[JiraChangedTickets]:
    return JiraChangeFilter.from_arguments(change, **arguments).applied_to(_tickets(), KNOWN)


def _keys(change: str, **arguments: str) -> dict[str | None, list[str]]:
    return {found.person: [ticket.key for ticket in found.tickets] for found in _run(change, **arguments)}


@pytest.mark.parametrize(
    ("change", "keys"),
    [
        ("status=Done", ["ENG-1", "ENG-3"]),
        ("status = 'done'", ["ENG-1", "ENG-3"]),
        ("status=Closed", ["ENG-2", "ENG-4"]),
        ("open_or_done=done", ["ENG-1", "ENG-2", "ENG-3"]),
        ("closed", ["ENG-1", "ENG-2", "ENG-3"]),
        ("Done", ["ENG-1", "ENG-2", "ENG-3"]),
        ("open or done = closed", ["ENG-1", "ENG-2", "ENG-3"]),
        ("reopened", ["ENG-3"]),
        ("open_or_done=open", ["ENG-3"]),
        ("open_or_done", ["ENG-1", "ENG-2", "ENG-3"]),
        ("status", ["ENG-1", "ENG-2", "ENG-3", "ENG-4"]),
        ("fix version = 2.12", ["ENG-5"]),
        ("release", ["ENG-5"]),
        ("fix_version=v2.13", []),
        ("type=Bug", []),
        ("priority", []),
        ("any", ["ENG-1", "ENG-2", "ENG-3", "ENG-4", "ENG-5"]),
    ],
)
def test_what_was_changed(change: str, keys: list[str]):
    assert _keys(change) == {None: keys}


def test_a_ticket_changed_twice_counts_once_and_one_changed_back_still_counts():
    [found] = _run("closed")

    assert found.summary("", JiraProfileFilter()) == (
        "Total: 3 of 7 tickets have such a change. Today 2 of them are done and 1 is not. Jira no longer has the "
        "status Old; it counts as neither open nor done."
    )
    assert [len(ticket.history) for ticket in found.tickets] == [1, 1, 1]


def test_the_person_is_looked_for_in_the_history_and_named_in_full():
    [found] = _run("status=Done", changed_by="jan")

    assert found.summary("project = ENG", JiraProfileFilter()) == (
        "Total: 1 of 7 tickets have such a change, made by Jan Bär. Today 0 of them are done and 1 is not."
    )
    assert JiraChangedTickets.latest(found.tickets[0]) == "2026-08-02 10:00 Jan Bär: status: To Do → Done"
    assert _keys("closed", changed_by="Bar") == {"Jan Bär": ["ENG-3"]}


def test_two_people_of_one_name_are_given_apart():
    assert _keys("closed", changed_by="anna") == {"Anna Keller": ["ENG-2"], "Anna Meier": ["ENG-1"]}


def test_two_people_with_the_same_full_name_are_told_apart_by_the_account():
    twin = JiraPerson(id="acc-9", name="Anna Meier")
    tickets = [
        T.ticket("ENG-1", [T.entry("2026-08-01T10:00", T.ANNA_MEIER, T.change("summary"))], status=T.TO_DO),
        T.ticket("ENG-2", [T.entry("2026-08-01T10:00", twin, T.change("summary"))], status=T.TO_DO),
    ]
    found = JiraChangeFilter.from_arguments("title", changed_by="Anna Meier").applied_to(tickets, KNOWN)

    assert [(one.person, len(one.tickets)) for one in found] == [
        ("Anna Meier (account acc-1)", 1),
        ("Anna Meier (account acc-9)", 1),
    ]


@pytest.mark.parametrize("name", ["Zoe", "Jana"])
def test_an_unknown_name_and_a_person_without_such_a_change_read_the_same(name: str):
    [found] = _run("status=Done", changed_by=name)

    assert found.nobody_matched
    assert found.summary("", JiraProfileFilter()) == (
        f"Total: 0 tickets. Nobody whose name matches '{name}' made such a change. Those who did: Anna Meier, Jan "
        "Bär. Either the name is written differently in Jira, or this person made no such change."
    )


def test_nobody_at_all_made_such_a_change():
    [found] = _run("priority", changed_by="Zoe")

    assert "Nobody else did either. Either the name" in found.summary("", JiraProfileFilter())


def test_at_most_ten_people_are_named():
    tickets = [
        T.ticket(
            f"ENG-{number}",
            [T.entry("2026-08-01T10:00", JiraPerson(id=f"{number}", name=f"P{number:02} Doe"), T.change("summary"))],
            status=T.TO_DO,
        )
        for number in range(12)
    ]
    [found] = JiraChangeFilter.from_arguments("title", changed_by="Zoe").applied_to(tickets, KNOWN)

    assert "P09 Doe and 2 more. Either" in found.summary("", JiraProfileFilter())


def test_a_change_without_an_author_or_a_name_counts_but_matches_nobody():
    tickets = [
        T.ticket("ENG-1", [T.entry("2026-08-01T10:00", None, T.moved(T.TO_DO, T.DONE))], status=T.DONE),
        T.ticket("ENG-2", [T.entry("2026-08-01T10:00", T.NAMELESS, T.moved(T.TO_DO, T.DONE))], status=T.DONE),
    ]

    [found] = JiraChangeFilter.from_arguments("closed").applied_to(tickets, KNOWN)
    assert [JiraChangedTickets.latest(ticket).split(": ")[0] for ticket in found.tickets] == [
        "2026-08-01 10:00 unknown"
    ] * 2
    [nobody] = JiraChangeFilter.from_arguments("closed", changed_by="unknown").applied_to(tickets, KNOWN)
    assert nobody.nobody_matched


@pytest.mark.parametrize(
    ("days", "keys"),
    [
        ({"change_since": "2026-08-01"}, ["ENG-2", "ENG-3"]),
        ({"change_until": "2026-07-31"}, ["ENG-1"]),
        ({"change_since": "2026-08-01", "change_until": "2026-08-01"}, ["ENG-2"]),
        ({"change_since": "2026-08-02", "changed_by": "Anna Keller"}, []),
    ],
)
def test_a_period_has_whole_days_and_holds_for_the_same_change(days: dict[str, str], keys: list[str]):
    assert [ticket.key for found in _run("closed", **days) for ticket in found.tickets] == keys


def test_with_a_period_the_number_looked_at_is_not_given():
    [found] = _run("closed", change_since="2026-08-02")

    assert (
        found.summary("", JiraProfileFilter())
        == "Total: 1 ticket has such a change. Today 0 of them are done and 1 is not."
    )


def test_the_dates_narrow_the_search_by_one_day_more():
    """Jira's `updated` can be older than the last change."""
    both = JiraChangeFilter.from_arguments("closed", change_since="2026-08-01", change_until="2026-08-31")

    assert both.date_clauses == ['updated >= "2026-07-31"', 'created <= "2026-09-01"']
    assert JiraChangeFilter.from_arguments("closed").date_clauses == []
    endless = JiraChangeFilter.from_arguments("closed", change_since="0001-01-01", change_until="9999-12-31")
    assert endless.date_clauses == []


@pytest.mark.parametrize(
    ("arguments", "period"),
    [
        ({}, "in the whole history"),
        ({"change_since": "2026-08-01"}, "since 2026-08-01, this day included"),
        ({"change_until": "2026-08-31"}, "until 2026-08-31, this day included"),
        (
            {"change_since": "2026-08-01", "change_until": "2026-08-31"},
            "from 2026-08-01 to 2026-08-31, both days included",
        ),
    ],
)
def test_the_period_is_always_named(arguments: dict[str, str], period: str):
    changed = JiraChangeFilter.from_arguments("status=Done", **arguments)

    assert changed.description("", KNOWN.statuses) == (
        f"Only tickets with this change: status changed to Done, {period}."
    )


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ("closed", "closed (from a status that is not done to one that is)"),
        ("reopened", "reopened (from done to a status that is not)"),
        ("open_or_done", "closed or reopened"),
        ("fix_version=2.12", "fix version changed to 2.12"),
        ("assignee", "assignee changed"),
        (
            "any",
            "any change of status, resolution, priority, type, assignee, reporter, fix version, component, label, "
            "due, title, description",
        ),
    ],
)
def test_the_result_says_which_change(change: str, said: str):
    assert f"change: {said}, in the" in JiraChangeFilter.from_arguments(change).description("", [])


@pytest.mark.parametrize("change", ["any", "status", "open_or_done"])
def test_a_status_beside_an_open_question_does_not_tell_who_set_it(change: str):
    changed = JiraChangeFilter.from_arguments(change, changed_by="Anna")

    for condition in ("status = Done", "project = ENG AND statusCategory != Done"):
        assert changed.description(condition, KNOWN.statuses).endswith("This does not tell who set that status.")
    assert "does not tell" not in changed.description("project = ENG", KNOWN.statuses)
    named = JiraChangeFilter.from_arguments("status=Done").description("status = Done", KNOWN.statuses)
    assert "does not tell" not in named


@pytest.mark.parametrize(
    ("condition", "change", "clashes"),
    [
        ("status = Done", "status=Done", True),
        ("status = 3", "status=Done", True),
        ("statusCategory = Done", "status=Done", True),
        ("status = Closed", "status=Done", True),
        ("status = Done", "open_or_done=done", True),
        ("project = ENG AND statusCategory in (Done)", "closed", True),
        ("status = Done OR status = Closed", "closed", True),
        ("NOT statusCategory != Done", "closed", True),
        ("statusCategory != Done", "reopened", True),
        ('status = "To Do"', "reopened", True),
        ('status = "In Progress"', "status=In Progress", True),
        ('status = "To Do"', "status=In Progress", False),
        ("statusCategory != Done", "closed", False),
        ("NOT status = Done", "status=Done", False),
        ("status != Done", "status=Done", False),
        ('status = "In Progress"', "closed", False),
        ("status = Done", "reopened", False),
        ("NOT (type = Bug OR status = Done)", "closed", False),
        ("NOT (type = Bug OR statusCategory != Done)", "closed", True),
        ("NOT (status = Done OR status = Closed)", "closed", False),
        ('NOT (status = Done OR status = Closed OR status = "Won\'t do")', "reopened", True),
        ("status = Done", "assignee", False),
        ("status = Done", "status", False),
        ("status was Done", "closed", False),
        ("project = ENG", "status=Done", False),
        ("resolution = Done", "status=Done", False),
        ('labels = "status = Done"', "status=Done", False),
    ],
)
def test_the_status_of_today_must_not_be_the_one_the_change_leads_to(condition: str, change: str, clashes: bool):
    assert JiraChangeFilter.from_arguments(change).clashes_with(condition, KNOWN.statuses) is clashes


@pytest.mark.parametrize(
    "arguments",
    [
        {"changed_by": "Anna"},
        {"change_since": "2026-08-01"},
        {"change_until": "2026-08-01"},
        {"grouped_by_person": True},
    ],
)
def test_who_and_when_need_what(arguments: dict[str, str | bool]):
    for change in (None, "", " ", []):
        with pytest.raises(JiraCallRefusedError, match="need change. Say which change"):
            JiraChangeFilter.from_arguments(change, **arguments)


def test_a_call_without_any_of_the_arguments_is_not_about_changes():
    assert JiraChangeFilter.from_arguments(None, "", None, " ") is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("sprint", "change cannot be sprint. It can be: any, status, open_or_done, resolution"),
        ("=Done", "change cannot be empty. It can be"),
        ("assignee=Anna", "cannot be selected by who became the assignee. Tell the user so."),
        ("reporter=Anna", "without a name"),
        ("title=x", "change can only be title, without a new value"),
        ("any=x", "change can only be any, without a new value"),
        ("open_or_done=maybe", "open_or_done=done or open_or_done=open"),
        (["status=Done", "assignee"], "Make one call per change"),
    ],
)
def test_a_change_nobody_can_ask_for_is_refused(change: str | list[str], message: str):
    with pytest.raises(JiraCallRefusedError, match=re.escape(message)) as refused:
        JiraChangeFilter.from_arguments(change)
    assert refused.value.reason is RefusalReason.INVALID_QUERY


@pytest.mark.parametrize(
    ("days", "message"),
    [
        ({"change_since": "last week"}, "change_since is written YYYY-MM-DD"),
        ({"change_until": "31.08.2026"}, "change_until is written YYYY-MM-DD"),
        ({"change_since": "2026-08-02", "change_until": "2026-08-01"}, "change_since is after change_until"),
    ],
)
def test_a_day_that_is_none_is_refused(days: dict[str, str], message: str):
    with pytest.raises(JiraCallRefusedError, match=message):
        JiraChangeFilter.from_arguments("closed", **days)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("fix_version=9.9", "no fix version 9.9 is known. The values there are: v2.12, v2.13."),
        ("status=Open", "The values there are: Closed, Done, In Progress, Odd, Old, To Do, Won't do. For every done"),
        ("resolution=Fixed", "The values there are: (none)."),
    ],
)
def test_a_value_nobody_knows_gets_no_number(change: str, message: str):
    tickets = [*_tickets(), T.ticket("ENG-8", [T.entry("2026-08-01T10:00", T.JAN, T.moved(T.TO_DO, DELETED))])]
    with pytest.raises(JiraCallRefusedError, match=re.escape(message)) as refused:
        JiraChangeFilter.from_arguments(change).applied_to(tickets, KNOWN)
    assert refused.value.reason is RefusalReason.UNKNOWN_VALUE


def test_a_renamed_status_is_found_by_its_id_and_by_its_old_name():
    old = JiraStatus(id="3", name="Finished")
    tickets = [T.ticket("ENG-1", [T.entry("2026-08-01T10:00", T.JAN, T.moved(T.TO_DO, old))], status=T.DONE)]

    for change in ("status=Done", "status=Finished", "closed"):
        [found] = JiraChangeFilter.from_arguments(change).applied_to(tickets, KNOWN)
        assert len(found.tickets) == 1


def test_a_deleted_status_is_neither_open_nor_done():
    tickets = [T.ticket("ENG-1", [T.entry("2026-08-01T10:00", T.JAN, T.moved(T.DONE, DELETED))], status=T.DONE)]
    [found] = JiraChangeFilter.from_arguments("reopened").applied_to(tickets, KNOWN)

    assert found.tickets == []
    assert found.summary("", JiraProfileFilter()) == (
        "Total: 0 of 1 tickets have such a change. Jira no longer has the status Old; it counts as neither open nor "
        "done."
    )


PERIOD = {"change_since": "2026-08-01"}


@pytest.mark.parametrize("days", [{}, PERIOD])
def test_a_misspelt_value_is_refused_also_without_a_ticket_to_look_at(days: dict[str, str]):
    for change in ("status=Dnoe", "type=Bgu", "fix_version=9.9"):
        with pytest.raises(JiraCallRefusedError, match="No number is given: no .* is known. The values there are: "):
            JiraChangeFilter.from_arguments(change, **days).applied_to([], KNOWN)


def test_a_value_jira_does_not_list_could_not_be_checked_without_a_ticket():
    [found] = JiraChangeFilter.from_arguments("priority=Hihg", **PERIOD).applied_to([], KNOWN)

    assert found.summary("", JiraProfileFilter()) == (
        "Total: 0 tickets have such a change. No ticket could be looked at, so it could not be checked whether there "
        "is a priority Hihg. Tell the user so."
    )
    [closed] = JiraChangeFilter.from_arguments("closed", **PERIOD).applied_to([], KNOWN)
    assert closed.summary("", JiraProfileFilter()) == "Total: 0 tickets have such a change."
    assert closed.summary("", JiraProfileFilter(text="type = Bug")) == (
        "Total: 0 tickets have such a change among those this assistant may see."
    )


def test_a_name_gets_the_same_text_without_a_ticket_to_look_at():
    [found] = JiraChangeFilter.from_arguments("closed", changed_by="Zoe", **PERIOD).applied_to([], KNOWN)

    assert found.summary("", JiraProfileFilter()) == (
        "Total: 0 tickets. Nobody whose name matches 'Zoe' made such a change. Nobody else did either. Either the "
        "name is written differently in Jira, or this person made no such change."
    )


def test_only_the_changed_field_is_loaded():
    loads = {change: JiraChangeFilter.from_arguments(change).loads for change in ("closed", "release=2.12", "any")}

    assert loads == {"closed": JiraTicketField.STATUS, "release=2.12": JiraTicketField.FIX_VERSIONS, "any": "any"}


def test_tickets_changed_by_two_people_count_under_both():
    [found] = _run("status")

    assert JiraFieldName.CHANGED_BY.values_of(found.tickets)[2] == ["Anna Keller", "Jan Bär"]


def test_what_the_condition_already_says_about_today_is_not_repeated():
    [found] = _run("reopened")

    assert "Today" not in found.summary("statusCategory != Done", JiraProfileFilter())
    [found] = _run("status")
    assert "Today 3 of them are done and 1 is not. The condition already selects by status" in found.summary(
        "status != Done", JiraProfileFilter()
    )


def test_a_profile_that_sees_one_side_gets_no_number_of_today():
    [found] = _run("reopened")

    summary = found.summary("", JiraProfileFilter.of("resolution is EMPTY", T.STATUSES))

    assert "Only unresolved tickets are visible to this profile, so no share of done can be given." in summary
    assert "Today" not in summary


def test_the_profiles_own_filter_on_the_status_is_named_beside_today():
    [found] = _run("reopened")

    assert (
        "Today 0 of them are done and 1 is not. The fixed filter of this profile already selects by status, so these "
        "are not shares of all tickets."
    ) in found.summary("", JiraProfileFilter.of("status != Done", T.STATUSES))
