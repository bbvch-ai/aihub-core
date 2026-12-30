"""The ticket block grouped by fix version and type when the condition selects two or more versions the tickets
carry, and byte for byte as before otherwise."""

import re

import pytest
from swiss_ai_hub.core.jira import JiraTicket

from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_block import JiraTicketBlock
from swiss_ai_hub.agent.agents.jira_agent.jira_unknown_value import JiraUnknownValue

# GHC 0.326 and 0.327 as the import holds them: 16 and 21 tickets, none in both.
RELEASES = {
    "0.326": {"Bug": [195], "Story": [2, 18, 19, 171, 173, 270], "Task": [11, 170, 200, 201, 202, 203, 204, 205, 267]},
    "0.327": {
        "Bug": [22, 49, 129, 208, 282, 310, 311, 312, 313],
        "Story": [4, 12, 16, 144, 154, 155, 156, 172],
        "Task": [1, 98, 194, 283],
    },
}


def _ticket(number: int, issue_type: str | None, versions: list[str]) -> JiraTicket:
    key = f"GHC-{number}"
    return JiraTicket(
        key=key,
        url=f"https://jira.example.com/browse/{key}",
        project="GHC",
        issue_type=issue_type,
        summary=f"Summary of {key}",
        fix_versions=versions,
    )


TICKETS = sorted(
    (
        _ticket(number, issue_type, [version])
        for version, types in RELEASES.items()
        for issue_type, numbers in types.items()
        for number in numbers
    ),
    key=lambda ticket: -int(ticket.key.split("-")[1]),
)


def _block(condition: str, tickets: list[JiraTicket] = TICKETS) -> JiraTicketBlock:
    return JiraTicketBlock(tickets=tickets, versions=JiraUnknownValue.named_versions(condition))


def _placement(text: str) -> dict[str, str]:
    """Each key with the type heading it stands under."""
    placed, heading = {}, ""
    for line in text.splitlines():
        if line.startswith("### "):
            heading = line[4:]
        elif found := re.match(r'<TICKET key="([^"]+)"', line):
            placed[found[1]] = heading
    return placed


def test_a_comparison_of_two_releases_is_grouped_by_version_then_type():
    block = _block('fixVersion in ("0.326", "0.327")')
    text = block.text

    assert block.grouped
    headings = [line for line in text.splitlines() if line.startswith("#")]
    assert headings == [
        "## Fix version 0.326 (16)",
        "### Fix version 0.326 · Task (9)",
        "### Fix version 0.326 · Story (6)",
        "### Fix version 0.326 · Bug (1)",
        "## Fix version 0.327 (21)",
        "### Fix version 0.327 · Bug (9)",
        "### Fix version 0.327 · Story (8)",
        "### Fix version 0.327 · Task (4)",
    ]
    placement = _placement(text)
    assert len(placement) == 37
    assert all(block.opening_tag(ticket) in text for ticket in TICKETS)
    assert (placement["GHC-11"], placement["GHC-282"]) == (
        "Fix version 0.326 · Task (9)",
        "Fix version 0.327 · Bug (9)",
    )
    for version, types in RELEASES.items():
        for issue_type, numbers in types.items():
            assert {f"GHC-{number}" for number in numbers} == {
                key for key, heading in placement.items() if heading.startswith(f"Fix version {version} · {issue_type}")
            }
    keys = [key for key, heading in placement.items() if heading.startswith("Fix version 0.326 · Task")]
    assert keys == [f"GHC-{number}" for number in RELEASES["0.326"]["Task"]], "by project and number"
    assert block.is_in(f"before\n{text}\nafter")


def test_a_ticket_in_both_versions_and_one_in_neither_get_their_own_groups_last():
    tickets = [
        *TICKETS[:3],
        _ticket(900, "Bug", ["0.327", "0.326"]),
        _ticket(901, None, []),
    ]

    headings = [line for line in _block('fixVersion in ("0.327", "0.326")', tickets).text.splitlines() if "#" in line]

    assert headings[-4:] == [
        "## Fix versions 0.326, 0.327 (1)",
        "### Fix versions 0.326, 0.327 · Bug (1)",
        "## None of 0.326, 0.327 (1)",
        "### None of 0.326, 0.327 · (none) (1)",
    ]


@pytest.mark.parametrize(
    "condition",
    [
        'fixVersion = "0.327"',
        "fixVersion in (10010, 10020)",
        'NOT fixVersion in ("0.326", "0.327")',
        '!(fixVersion in ("0.326", "0.327"))',
        'fixVersion not in ("0.326", "0.327")',
        'affectedVersion in ("0.326", "0.327")',
        'fixVersion in releasedVersions("GHC")',
        'summary ~ "fixVersion in (0.326, 0.327)"',
        "",
    ],
)
def test_anything_but_two_named_versions_keeps_the_block_as_it_was(condition: str):
    block = _block(condition)

    assert not block.grouped
    assert block.text == "\n\n".join(JiraTicketBlock.render(ticket) for ticket in TICKETS)


@pytest.mark.parametrize(
    "condition",
    [
        'fixVersion = "0.327" OR fixVersion = "0.326"',
        '"fixVersion" in ("0.326", "0.327")',
        "\"FIX VERSION\" in ('0.326', '0.327')",
        'fixVersions in ("0.326", "0.327") AND type = Bug',
    ],
)
def test_two_named_versions_are_read_however_the_condition_writes_them(condition: str):
    assert _block(condition).grouped


def _with_status(ticket: JiraTicket, status: str, category: str | None) -> JiraTicket:
    return ticket.model_copy(update={"status": status, "status_category": category})


IN_PROGRESS = _with_status(_ticket(231, "Bug", ["4.0"]), "In Progress", "indeterminate")
TO_DO = _with_status(_ticket(233, "Task", ["4.0"]), "To Do", "new")
DONE = _with_status(_ticket(230, "Bug", ["4.0"]), "Done", "done")
WITHOUT_CATEGORY = _with_status(_ticket(229, "Bug", ["4.0"]), "Done", None)


@pytest.mark.parametrize("ticket", [IN_PROGRESS, TO_DO])
def test_a_ticket_jira_does_not_count_as_done_is_marked(ticket: JiraTicket):
    opening = JiraTicketBlock.render(ticket).splitlines()[0]

    assert opening.endswith(f'status="{ticket.status}" done="no">')


@pytest.mark.parametrize("ticket", [DONE, WITHOUT_CATEGORY])
def test_a_done_ticket_and_one_without_a_category_are_not_marked(ticket: JiraTicket):
    assert "done=" not in JiraTicketBlock.render(ticket)


def test_the_tickets_not_done_are_counted_by_type():
    block = _block("", [DONE, TO_DO, IN_PROGRESS, WITHOUT_CATEGORY, _ticket(228, None, [])])

    assert block.not_done == [TO_DO, IN_PROGRESS]
    assert block.not_done_by_type == "Bug 1, Task 1"


def test_a_grouped_block_marks_the_tickets_not_done_too():
    block = _block('fixVersion in ("4.0", "4.1")', [DONE, IN_PROGRESS, _ticket(240, "Bug", ["4.1"])])

    assert block.grouped
    assert re.findall(r'<TICKET key="([^"]+)"[^>]* done="no">', block.text) == ["GHC-231"]


def test_a_block_of_done_tickets_reads_exactly_as_before_the_marking():
    """The release-notes measurement was made on this text; a changed prompt would need a new one."""
    assert _block("", [DONE, _with_status(_ticket(228, "Story", ["4.0"]), "Done", "done")]).text == (
        '<TICKET key="GHC-230" url="https://jira.example.com/browse/GHC-230" type="Bug" status="Done">\n'
        "Summary: Summary of GHC-230\n"
        "Fix versions: 4.0\n"
        "</TICKET>\n\n"
        '<TICKET key="GHC-228" url="https://jira.example.com/browse/GHC-228" type="Story" status="Done">\n'
        "Summary: Summary of GHC-228\n"
        "Fix versions: 4.0\n"
        "</TICKET>"
    )
