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
