from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from functools import reduce
from itertools import product
from operator import and_, or_
from typing import Annotated

from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName

type _Case = tuple[bool, bool]
"""Whether Jira finds a ticket without a value, and whether it would if `!=` held for such a ticket."""
_NOT_FOUND, _FOUND, _LEFT_OUT = (False, False), (True, True), (False, True)
_ALWAYS_FILLED = {
    *("project", "category", "issuetype", "type", "status", "statuscategory", "key", "issuekey", "issue", "id"),
    *("created", "createddate", "updated", "updateddate", "creator", "summary", "hierarchylevel"),
}


class JiraEmptyLeftOut:
    """For `!=`, `not in` and NOT Jira leaves out every ticket whose field is empty, so "not in component A" lacks all
    tickets without a component. This finds the fields where a condition does so and does not say that it means it."""

    @classmethod
    def fields(
        cls,
        condition: Annotated[str, "A JQL condition"],
        extra: Annotated[JiraExtraFields, "The fields beside those every Jira has"],
    ) -> dict[str, str]:
        """By the name in the condition what is missing, e.g. `a fix version`."""
        read = JiraCondition.read(condition)
        clauses = [(cls._field(clause, extra), clause) for clause in read.clauses]
        asked = {
            field: clause.field
            for field, clause in clauses
            if clause.leaves_out_values and clause.field not in _ALWAYS_FILLED
        }
        return {
            written: field.missing if isinstance(field, JiraExtraField | JiraFieldName) else f"a value of {written}"
            for field, written in asked.items()
            if cls._loses(read, [(own == field and not clause.about_the_past, clause) for own, clause in clauses])
        }

    @classmethod
    def line(
        cls,
        condition: Annotated[str, "The whole condition, typed JQL included"],
        extra: Annotated[JiraExtraFields, "The fields beside those every Jira has"],
    ) -> str | None:
        """Said whenever it is so: the user may have typed it, or the query model never said what it means."""
        missing = " or ".join(cls.fields(condition, extra).values())
        return f'Tickets without {missing} can be missing here: Jira leaves them out for "not".' if missing else None

    @classmethod
    def keeps_all(
        cls,
        before: Annotated[str, "The condition that was sent back"],
        after: Annotated[str, "What the model wrote instead"],
        extra: Annotated[JiraExtraFields, "The fields beside those every Jira has"],
    ) -> bool:
        """Whether the model only said what it means, and lost or turned round nothing else."""
        asked, now = (
            {
                (cls._field(clause, extra), clause.excludes, text.casefold())
                for clause in JiraCondition.read(condition).clauses
                for text in [*clause.values, *(function.name for function in clause.functions)] or [""]
            }
            for condition in (before, after)
        )
        return asked <= now

    @classmethod
    def lacks_brackets(
        cls,
        condition: Annotated[str, "A JQL condition"],
        extra: Annotated[JiraExtraFields, "The fields beside those every Jira has"],
    ) -> list[str]:
        """The fields X of `type = Bug AND X != "A" OR X is EMPTY`: AND binds first, so tickets of every type without X
        would count as well."""
        return list(dict.fromkeys(cls._loose(JiraCondition.read(condition), extra)))

    @classmethod
    def _loose(cls, part: JiraCondition, extra: JiraExtraFields) -> Iterator[str]:
        choices = [[clause for one in parts for clause in one.clauses] for parts in part.alternatives]
        for asked, other in product(choices, repeat=2) if not part.negated else ():
            yield from (clause.field for clause in asked if cls._stands_apart(clause, asked, other, extra))
        for parts in part.alternatives:
            for one in parts:
                yield from cls._loose(one, extra)

    @classmethod
    def _stands_apart(
        cls,
        clause: JiraConditionClause,
        asked: Sequence[JiraConditionClause],
        other: Sequence[JiraConditionClause],
        extra: JiraExtraFields,
    ) -> bool:
        """Whether it is the `X is EMPTY` for an `X != "A"` in the other choice, whose further clauses it lacks."""
        if not clause.names_empty or clause.excludes:
            return False
        field = cls._field(clause, extra)
        excluded, beside = [], []
        for choice in (asked, other):
            excluded.append(any(one.leaves_out_values and cls._field(one, extra) == field for one in choice))
            beside.append({cls._text(one) for one in choice if cls._field(one, extra) != field})
        return excluded == [False, True] and beside[0] != beside[1]

    @staticmethod
    def _field(clause: JiraConditionClause, extra: JiraExtraFields) -> JiraExtraField | JiraFieldName | str:
        """One field has several names in JQL."""
        named = next((field for field in extra.every if field.is_named_by(clause)), None)
        return named or JiraFieldName.of_clause(clause) or clause.field

    @classmethod
    def _loses(cls, read: JiraCondition, clauses: Sequence[tuple[bool, JiraConditionClause]]) -> bool:
        """Whatever the other clauses say of the ticket. One that stands there twice says the same both times."""
        others = [cls._text(clause) for of_field, clause in clauses if not of_field]
        repeated = [text for text, times in Counter(others).items() if times > 1]
        for cases in product(({_NOT_FOUND}, {_FOUND}), repeat=len(repeated)):
            known = dict(zip(repeated, cases, strict=True))
            found = [
                {cls._case(clause)} if of_field else known.get(cls._text(clause), {_NOT_FOUND, _FOUND})
                for of_field, clause in clauses
            ]
            if _LEFT_OUT in cls._joined(read, iter(found)):
                return True
        return False

    @staticmethod
    def _text(clause: JiraConditionClause) -> str:
        return " ".join([clause.field, *(token.text for token in clause.tokens), str(clause.under_not)])

    @staticmethod
    def _case(clause: JiraConditionClause) -> _Case:
        if clause.names_empty:
            return _NOT_FOUND if clause.excludes else _FOUND
        return _LEFT_OUT if clause.leaves_out_values else _NOT_FOUND

    @classmethod
    def _joined(cls, part: JiraCondition, found: Iterator[set[_Case]], under_not: bool = False) -> set[_Case]:
        """The clauses in the order they stand. A NOT, already in each of them, turns AND into OR."""
        if part.clause is not None:
            return next(found)
        under_not = under_not != part.negated
        inner, outer = (or_, and_) if under_not else (and_, or_)
        groups = [[cls._joined(one, found, under_not) for one in parts] for parts in part.alternatives]
        return cls._all(outer, [cls._all(inner, group) for group in groups])

    @staticmethod
    def _all(join: Callable[[bool, bool], bool], parts: Sequence[set[_Case]]) -> set[_Case]:
        return reduce(lambda left, right: {(join(a, c), join(b, d)) for (a, b), (c, d) in product(left, right)}, parts)
