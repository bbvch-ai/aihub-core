"""Words in tickets: where a match may begin and end, what is no text of a ticket, and Jira's own comment search."""

import pytest
from swiss_ai_hub.core.jira import JiraTicketField

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_term import JiraTerm
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_term_place import JiraTermPlace
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tickets import JiraTickets as T


def _words(term: str, text: str) -> set[str]:
    return JiraTerm(text=term).matched_in(JiraTerm.readable(text))


@pytest.mark.parametrize(
    ("term", "text", "words"),
    [
        ("query node", "the QueryNode crashed", {"QueryNode"}),
        ("query node", "query-node, querynode", {"query-node", "querynode"}),
        ("QueryNode", "a query node", {"query node"}),
        ("query node", "{{QueryNode}}", {"QueryNode"}),
        ("node", "queryNode", {"Node"}),
        ("login page", "Login-Page", {"Login-Page"}),
        ("AI", "an AI agent", {"AI"}),
        ("api", "APIs and the API.", {"APIs", "API"}),
        ("acces", "Accès refusé", {"Acces"}),
        ("Accès", "acces", {"acces"}),
        ("Straße", "strasse", {"strasse"}),
        ("x y", "{color:red}x{color} y", {"x y"}),
        ("code", "{code:java}int{code} the code", {"code"}),
        ("mypy", "mypy_plugin", {"mypy_plugin"}),
        ("2.6.2", "fixed in 2.6.2.", {"2.6.2"}),
        ("2.12", "fixed in v2.12, not V2.12", {"2.12"}),
        ("report", "[the report|https://x.example.com/a]", {"report"}),
        ("report", "see [the report](https://x.example.com/a)", {"report"}),
        ("C++", "in C++ code", {"C++"}),
        ("IT", "IT and its", {"IT", "its"}),
        ("US", "US and us", {"US", "us"}),
        ("REST", "REST, restart", {"REST", "restart"}),
        ("Java", "Java or JavaScript", {"Java", "JavaScript"}),
    ],
)
def test_a_term_is_found_and_the_whole_word_is_named(term: str, text: str, words: set[str]):
    assert _words(term, text) == words


@pytest.mark.parametrize(
    ("term", "text"),
    [
        ("AI", "Email"),
        ("AI", "EMAIL"),
        ("AI", "FAILED"),
        ("UI", "Rebuild"),
        ("CI", "Specific"),
        ("API", "Rapid"),
        ("API", "via Pia"),
        ("2.6.2", "2.6.25"),
        ("12.1", "12.15"),
        ("2.12", "rev2.12"),
        ("2.1", "v2.12"),
        ("java", "{code:java}int{code}"),
        ("color", "{color:red}y{color}"),
        ("AI", "https://git.example.com/bbvch-ai/x"),
        ("AI", "[notes|https://x.example.com/ai]"),
        ("AI", "<https://x.example.com/ai> done"),
        ("pull", "www.example.com/pull"),
    ],
)
def test_a_term_is_not_found_inside_a_word_or_an_address(term: str, text: str):
    assert _words(term, text) == set()


def _tickets():
    return [
        T.ticket("ENG-1", summary="REST restart", description="rest"),
        T.ticket("ENG-2", summary="Log", description="in the restart"),
        T.ticket("ENG-3", summary="Nothing", description=""),
        T.ticket("ENG-4", summary="Email", description="gRPC"),
    ]


def test_both_groups_are_given_with_the_words_matched():
    found = JiraTermMatch.of(_tickets(), ["gRPC", "REST"], JiraTermPlace.TITLE_OR_DESCRIPTION)

    assert [ticket.key for ticket in found.with_words] == ["ENG-1", "ENG-2", "ENG-4"]
    assert [ticket.key for ticket in found.without_words] == ["ENG-3"]
    assert found.lines == [
        "With at least one of the words in the title or description: 3 of 4 (75.0 %). With none of them: 1.",
        "- REST: 2 tickets (words matched: restart 2, REST 1, rest 1)",
        "- gRPC: 1 ticket (words matched: gRPC 1)",
        "Most: REST (2). Fewest: gRPC (1).",
        "A ticket with several of the words counts under each.",
    ]


def test_a_phrase_does_not_reach_from_the_title_into_the_description():
    assert JiraTermMatch.of(_tickets(), ["log in"], JiraTermPlace.TITLE_OR_DESCRIPTION).with_words == []


def test_only_the_place_asked_for_is_read():
    tickets = [T.ticket("ENG-1", summary="REST")]

    assert JiraTermMatch.of(tickets, ["rest"], JiraTermPlace.TITLE).with_words == tickets
    with pytest.raises(LookupError):
        JiraTermMatch.of(tickets, ["rest"], JiraTermPlace.DESCRIPTION)


def test_at_most_eight_words_are_listed():
    tickets = [T.ticket(f"ENG-{number}", summary=f"rest{'abcdefghij'[number]}") for number in range(10)]
    line = JiraTermMatch.of(tickets, ["rest"], JiraTermPlace.TITLE).lines[1]

    assert line.count("rest") == 9
    assert line.endswith(", and others)")


@pytest.mark.parametrize(
    ("term", "clause"),
    [
        ("regression", r'comment ~ "\"regression\"" OR comment ~ "regression*"'),
        ("memory leak", r'comment ~ "\"memory leak\""'),
        ("query-node", r'comment ~ "\"query\\-node\""'),
        ("API", r'comment ~ "\"API\""'),
        ("2.6.2", r'comment ~ "\"2.6.2\""'),
        ("python3", r'comment ~ "\"python3\""'),
        ("what?", r'comment ~ "\"what\\?\"" OR comment ~ "what\\?*"'),
        ('say "hello"', r'comment ~ "\"say \\\"hello\\\"\""'),
    ],
)
def test_words_in_comments_are_left_to_jira(term: str, clause: str):
    assert JiraTermMatch.comment_clause([term]) == clause


def test_any_of_several_words_in_a_comment():
    assert JiraTermMatch.comment_clause(["API", "AI"]) == r'comment ~ "\"API\"" OR comment ~ "\"AI\""'
    assert JiraTermMatch.comment_note(["API", "AI"]) == (
        "Only tickets with 'API' or 'AI' in a comment. Matched by Jira's own search in comments; the number is "
        "approximate."
    )
    assert "no proof that there are none" in JiraTermMatch.COMMENTS_FOUND_NONE


@pytest.mark.parametrize("term", ["-", "???", "https://x.example.com/ai"])
def test_something_that_is_no_word_is_refused(term: str):
    for search in (
        JiraTermMatch.comment_clause,
        lambda terms: JiraTermMatch.of(_tickets(), terms, JiraTermPlace.TITLE),
    ):
        with pytest.raises(JiraCallRefusedError, match="is not a word to look for"):
            search([term])


def test_a_search_for_nothing_or_in_texts_that_are_not_loaded_is_a_mistake_of_the_caller():
    with pytest.raises(ValueError, match="no word to look for"):
        JiraTermMatch.comment_clause([])
    with pytest.raises(ValueError, match="no word to look for"):
        JiraTermMatch.of(_tickets(), [], JiraTermPlace.TITLE)
    with pytest.raises(ValueError, match="searched by Jira"):
        JiraTermMatch.of(_tickets(), ["rest"], JiraTermPlace.COMMENTS)


def test_the_arguments_take_plain_spellings():
    assert JiraTermMatch.terms("mypy") == ["mypy"]
    assert JiraTermMatch.terms(["mypy ", "", "mypy", "ruff"]) == ["mypy", "ruff"]
    assert JiraTermMatch.terms(None) == []
    assert JiraTermPlace.named(None) is JiraTermPlace.TITLE_OR_DESCRIPTION
    assert JiraTermPlace.named("Title or description") is JiraTermPlace.TITLE_OR_DESCRIPTION
    assert JiraTermPlace.named("comment") is JiraTermPlace.COMMENTS
    with pytest.raises(JiraCallRefusedError, match="terms_in cannot be labels. It can be: title, description"):
        JiraTermPlace.named("labels")


def test_only_the_texts_asked_for_are_loaded():
    assert {place: place.ticket_fields for place in JiraTermPlace} == {
        JiraTermPlace.TITLE: [JiraTicketField.SUMMARY],
        JiraTermPlace.DESCRIPTION: [JiraTicketField.DESCRIPTION],
        JiraTermPlace.TITLE_OR_DESCRIPTION: [JiraTicketField.SUMMARY, JiraTicketField.DESCRIPTION],
        JiraTermPlace.COMMENTS: [],
    }
