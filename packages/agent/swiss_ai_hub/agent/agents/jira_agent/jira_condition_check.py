import re
from collections.abc import Sequence
from typing import Annotated, ClassVar

from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField

_PEOPLE = {"assignee", "reporter", "creator", "watcher", "voter", "worklogauthor"}
_OWN_ACCOUNT = {
    "currentuser",
    "watchedissues",
    "watchedworkitems",
    "votedissues",
    "votedworkitems",
    "issuehistory",
    "workitemhistory",
    "lastlogin",
    "currentlogin",
    "myapproval",
    "mypending",
}
_OWN_ACCOUNT_WITHOUT_A_NAME = {"componentsleadbyuser", "projectsleadbyuser", "spacesleadbyuser"}
_OF_OWN_PERMISSIONS = ("whereuserhaspermission", "whereuserhasrole")
_WITH_A_NAME = {"updatedby", "approver", "pendingby", "pendingapprovalby"}
_PLACE_OF_WORDS = {
    "text": "title_or_description",
    "summary": "title",
    "description": "description",
    "comment": "comments",
}
_QUOTES = "\"'«»‹›„“”‚‘’"
_POSITION_OF_A_SYNTAX_ERROR = re.compile(r"\(\D+\d+\D+\d+\)\W*$")
_FIRST_IN_QUOTES = re.compile(rf"(?<!\w)[{_QUOTES}](.+)")


class JiraConditionCheck:
    """Finds what would give a wrong number although Jira accepts it: a name Jira does not know finds no ticket and
    no error, its word search finds whole words only, and functions such as `currentUser()` mean the assistant's own
    account.

    A model that wrote such a condition is told which argument to use. The user's own JQL runs as typed, except for
    these functions. Everything else is left to Jira.
    """

    PERSON: ClassVar[str] = (
        "Nothing was selected: a person never stands in the request, because Jira answers a name it does not know with "
        "no ticket. Call again with the name in the argument assignee, reporter or changed_by, and the request without "
        "the person. Tickets cannot be selected by any other person field, nor without a person; group_by of "
        "count_tickets gives the numbers per person."
    )
    WORDS: ClassVar[str] = (
        "Nothing was selected: words never stand in the request, because Jira's text search finds whole words only. "
        "Call again with the words in the argument terms, terms_in {place}, and the request without them."
    )

    @classmethod
    def refuse_written(
        cls,
        condition: Annotated[str, "A condition a model wrote"],
        people: Annotated[Sequence[JiraExtraField], "Additional fields that hold a person"] = (),
    ) -> None:
        """Every problem is named at once, so that the next call can avoid them all."""
        clauses = JiraCondition.read(condition).clauses
        problems = [
            *cls._own_account(clauses),
            *([cls.PERSON] if any(cls._names_a_person(clause, people) for clause in clauses) else []),
            *(cls.WORDS.format(place=place) for clause in clauses if (place := cls._place_of_words(clause))),
        ]
        if problems:
            raise JiraCallRefusedError(" ".join(dict.fromkeys(problems)))

    @classmethod
    def refuse_unknown(
        cls,
        condition: Annotated[str, "A condition a model wrote and Jira refused"],
        problems: Annotated[Sequence[str], "What Jira said about it"],
    ) -> None:
        """A value or field Jira does not know: written again, the condition could select other tickets than asked for.
        In any language Jira quotes such a name first, and of a wrong operator something else. A syntax error can quote
        a name too, but ends with its place: "(line 1, character 9)"."""
        names = tuple(
            f"{cls._without_spaces(name)}{quote}"
            for clause in JiraCondition.read(condition).clauses
            for name in (clause.field, *clause.values)
            for quote in _QUOTES
        )
        unknown = [problem for problem in problems if not _POSITION_OF_A_SYNTAX_ERROR.search(problem)]
        quoted = [found[1] for problem in unknown if (found := _FIRST_IN_QUOTES.search(problem))]
        if any(cls._without_spaces(text).startswith(names) for text in quoted):
            said = " ".join(problems)
            raise JiraCallRefusedError(f"Nothing was selected. Jira said: {said}", RefusalReason.UNKNOWN_VALUE)

    @staticmethod
    def _without_spaces(text: str) -> str:
        return "".join(text.casefold().split())

    @classmethod
    def refuse_own_account(
        cls,
        condition: Annotated[str, "A condition the user typed"],
        name_needed: Annotated[str, "The sentence that asks the user for their name in Jira, in their language"],
    ) -> None:
        for refusal in cls._own_account(JiraCondition.read(condition).clauses):
            raise JiraCallRefusedError(refusal, user_sentence=name_needed)

    @staticmethod
    def _own_account(clauses: Sequence[JiraConditionClause]) -> list[str]:
        return [
            f"Nothing was selected: {function.name}() means this assistant's own account in Jira, not the user, so it "
            "cannot be used. For the user's own tickets ask for the name as Jira shows it."
            for clause in clauses
            for function in clause.functions
            if function.is_one_of(_OWN_ACCOUNT)
            or function.name.lower().endswith(_OF_OWN_PERMISSIONS)
            or (function.is_one_of(_OWN_ACCOUNT_WITHOUT_A_NAME) and not function.has_argument)
        ]

    @staticmethod
    def _names_a_person(clause: JiraConditionClause, people: Sequence[JiraExtraField]) -> bool:
        by_field = clause.field in _PEOPLE or any(field.is_named_by(clause) for field in people)
        by_function = any(function.is_one_of(_WITH_A_NAME) for function in clause.functions)
        return bool(clause.changed_by) or by_function or (by_field and bool(clause.values))

    @staticmethod
    def _place_of_words(clause: JiraConditionClause) -> str | None:
        searched = any(token.is_operator("~", "!~") for token in clause.tokens)
        return _PLACE_OF_WORDS.get(clause.field) if searched else None
