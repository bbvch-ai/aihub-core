import re
from collections.abc import Sequence
from typing import Annotated, ClassVar

from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_problem import JiraConditionProblem
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField

_PEOPLE = {"assignee", "reporter", "creator", "watcher", "voter", "worklogauthor"}
_WITH_AN_ARGUMENT = {"assignee", "reporter"}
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
_BY_WHOM = "updatedby"
_OF_A_PERSON = {"approver", "pendingby", "pendingapprovalby"}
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

    A model that wrote such a condition is told which argument to use. The user's own JQL runs as typed, with a note,
    except for these functions. Everything else is left to Jira.
    """

    UNKNOWN_NAME: ClassVar[str] = "Jira does not report a name it does not know: it then finds no ticket."
    WHOLE_WORDS: ClassVar[str] = "Jira's text search finds whole words only."
    SEARCH_BY_NAME: ClassVar[str] = (
        "Jira finds no ticket for a name it does not know. Offer the user to search by the person's name instead."
    )

    @classmethod
    def refuse_written(
        cls,
        condition: Annotated[str, "A condition a model wrote"],
        people: Annotated[Sequence[JiraExtraField], "Additional fields that hold a person"] = (),
    ) -> None:
        """Every problem is named at once, so that the next call can avoid them all."""
        if problems := cls.problems(condition, people):
            raise JiraCallRefusedError(" ".join(dict.fromkeys(problem.refusal for problem in problems)))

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
    def notes_on_typed(
        cls,
        condition: Annotated[str, "A condition the user typed"],
        people: Annotated[Sequence[JiraExtraField], "Additional fields that hold a person"] = (),
        name_needed: Annotated[str, "The sentence that asks the user for their name in Jira, in their language"] = "",
    ) -> list[JiraConditionProblem]:
        """One problem of each kind, for the notes beside the result."""
        problems = cls.problems(condition, people)
        for problem in problems:
            if problem.kind == "own_account":
                raise JiraCallRefusedError(problem.refusal, user_sentence=name_needed if problem.asks_for_name else "")
        return list({problem.kind: problem for problem in problems}.values())

    @classmethod
    def problems(
        cls,
        condition: Annotated[str, "A JQL condition"],
        people: Annotated[Sequence[JiraExtraField], "Additional fields that hold a person"] = (),
    ) -> list[JiraConditionProblem]:
        clauses = JiraCondition.read(condition).clauses
        found = [
            cls._own_account(function.name)
            for clause in clauses
            for function in clause.functions
            if function.is_one_of(_OWN_ACCOUNT)
            or function.name.lower().endswith(_OF_OWN_PERMISSIONS)
            or (function.is_one_of(_OWN_ACCOUNT_WITHOUT_A_NAME) and not function.has_argument)
        ]
        for clause in clauses:
            named = next((field for field in people if field.is_named_by(clause) and clause.values), None)
            if refusal := cls._additional_person_refusal(named) if named else cls._person_refusal(clause):
                found.append(JiraConditionProblem(kind="person", refusal=refusal, note=cls.UNKNOWN_NAME))
            if clause.field in _PLACE_OF_WORDS and any(token.is_operator("~", "!~") for token in clause.tokens):
                found.append(cls._words(_PLACE_OF_WORDS[clause.field]))
        return found

    @staticmethod
    def _own_account(function: str) -> JiraConditionProblem:
        if function.lower() == "currentuser":
            reason = (
                "is this assistant's own account in Jira, not the user. Ask the user for the name as Jira shows it."
            )
        else:
            reason = (
                "would mean this assistant's own account in Jira, not the user. Tell the user that it cannot be used."
            )
        return JiraConditionProblem(
            kind="own_account",
            refusal=f"Nothing was selected: {function}() {reason}",
            asks_for_name=function.lower() == "currentuser",
        )

    @classmethod
    def _person_refusal(cls, clause: JiraConditionClause) -> str | None:
        if clause.changed_by or any(function.is_one_of({_BY_WHOM}) for function in clause.functions):
            return (
                "Nothing was selected: who made a change never stands in the request. Call again with the name in the "
                "argument changed_by and what was changed in change, e.g. open_or_done=done, and the request without "
                "both."
            )
        for function in clause.functions:
            if function.is_one_of(_OF_A_PERSON):
                return f"Nothing was selected: tickets cannot be asked for by {function.name}. Tell the user so."
        if clause.field not in _PEOPLE or not clause.values:
            return None
        if clause.field not in _WITH_AN_ARGUMENT:
            return f"Nothing was selected: tickets cannot be asked for by {clause.field}. Tell the user so."
        if clause.about_the_past:
            return (
                f"Nothing was selected: who was {clause.field} in the past cannot be asked for. The argument "
                f"{clause.field} selects by who it is today. Tell the user so."
            )
        if clause.excludes:
            return (
                "Nothing was selected: tickets of everyone except one person cannot be selected. Call count_tickets "
                f"with group_by {clause.field} instead, without the person in the request."
            )
        return (
            "Nothing was selected: a person never stands in the request, because Jira answers a name it does not know "
            f"with no ticket. Call again with the name in the argument {clause.field} and the request without the "
            "person."
        )

    @staticmethod
    def _additional_person_refusal(field: JiraExtraField) -> str:
        return (
            f"Nothing was selected: tickets cannot be asked for by a person in {field.name}, because Jira answers a "
            f"name it does not know with no ticket. Call again without the person in the request, with {field.name} in "
            "group_by of count_tickets or in columns of find_tickets."
        )

    @classmethod
    def _words(cls, place: str) -> JiraConditionProblem:
        return JiraConditionProblem(
            kind="words",
            refusal="Nothing was selected: words never stand in the request, because Jira's text search finds whole "
            f"words only. Call again with the words in the argument terms, terms_in {place}, and the request without "
            "them.",
            note=cls.WHOLE_WORDS,
        )
