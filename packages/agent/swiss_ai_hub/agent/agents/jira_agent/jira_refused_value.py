import re
from collections.abc import Sequence
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_jql_token import JiraJqlToken
from swiss_ai_hub.agent.agents.jira_agent.jira_rejected_value import JiraRejectedValue

_HYPHENS = re.compile(r"(?<=\w)[-\u2010-\u2015]+(?=\w)")
_STATE_OF_A_SPRINT = re.compile(r"\s*\(\s*(?:id \d+, )?(?:running|active|future|closed)\s*\)$")
_BEFORE_A_VALUE = {"is", "was", "not"}
_ONE_QUOTE = str.maketrans(dict.fromkeys('"«»‹›„“”‚‘’', "'"))
_EMPTY = "empty"
_ONE_FIELD = [
    {"type", "issuetype"},
    {"status", "statuscategory"},
    {"component", "components"},
    {"fixversion", "fixversions"},
    {"parent", "epiclink", "epic"},
]


class JiraRefusedValue(BaseModel):
    """A value, or a whole clause, that Jira refused in a condition a model wrote. The model may then write a condition
    Jira accepts by leaving it out, and the number would be one over other tickets than asked for.

    Read from what stands in quotes in Jira's problem and not from its words, which depend on the kind of value and on
    the language of the account."""

    model_config = ConfigDict(frozen=True)

    clause: Annotated[JiraConditionClause, Field(description="Where it stood.")]
    value: Annotated[str, Field(description="Empty when Jira named only the field.")] = ""
    beside: Annotated[list[JiraConditionClause], Field(description="Every clause of that condition, this one too.")]

    @classmethod
    def all_in(
        cls,
        condition: Annotated[str, "The condition Jira refused"],
        problems: Annotated[Sequence[str], "What Jira said about it"],
    ) -> list[Self]:
        clauses = JiraCondition.read(condition).clauses
        found = []
        for problem in problems:
            named = [clause for clause in clauses if cls._names(problem, clause.field, f"{clause.field}/s")]
            by_value = [
                cls(clause=clause, value=value, beside=clauses)
                for clause in clauses
                for value in cls._written_in(clause)
                if cls._names(problem, value, f"{value}()")
            ]
            at_the_field = [refused for refused in by_value if refused.clause in named]
            found += at_the_field or by_value or [cls(clause=clause, beside=clauses) for clause in named]
        return found

    def is_lost_in(
        self,
        condition: Annotated[str, "The condition Jira accepted in the end"],
        extra: Annotated[Sequence[JiraExtraField], "The fields beside those every Jira has"] = (),
    ) -> bool:
        """Whether nothing is left of the field and nothing took its place: the same value of another field, or, for a
        field Jira does not know, a field that was not there before."""
        now = JiraCondition.read(condition).clauses
        if any(self._is_of_the_field(clause, extra) for clause in now):
            return False
        own = {self._folded(self.value)} if self.value else self._operands(self.clause)
        if any(operand in own for clause in now for operand in self._new_in(clause)):
            return False
        return bool(self.value) or {clause.field for clause in now} <= {clause.field for clause in self.beside}

    def is_kept_in(
        self,
        condition: Annotated[str, "The condition Jira accepted in the end"],
        extra: Annotated[Sequence[JiraExtraField], "The fields beside those every Jira has"] = (),
    ) -> bool:
        """Whether it only got another spelling, or another field where Jira refused the field. Anything else, a longer
        value too, can select other tickets, which the user must know."""
        now = [clause for clause in JiraCondition.read(condition).clauses if self._asks_alike(clause)]
        there = {text for clause in now if self._is_of_the_field(clause, extra) for text in self._texts_of(clause)}
        if not self.value:
            before = {(clause.field, text) for clause in self.beside for text in self._texts_of(clause)}
            elsewhere = {(clause.field, text) for clause in now for text in self._texts_of(clause)} - before
            there |= {text for _, text in elsewhere} - {_EMPTY}
        return bool(self._meant) and all(
            text in there or _STATE_OF_A_SPRINT.sub("", text) in there for text in self._meant
        )

    @property
    def _meant(self) -> list[str]:
        """The whole text Jira refused: of one without quotes it names a word, of a function the name."""
        texts, value = self._texts_of(self.clause), self._spelled(self.value)
        if not value or value in texts:
            return [value] if value else texts
        return [text for text in texts if f" {value} " in f" {text} "]

    def _asks_alike(self, clause: JiraConditionClause) -> bool:
        """`!=` and `not in` ask for the opposite, and so does `<` in place of `>`."""
        own, other = (
            {token.text[0] for token in each.tokens if token.is_operator("<", ">", "<=", ">=")}
            for each in (self.clause, clause)
        )
        return clause.excludes == self.clause.excludes and own == other

    @property
    def as_rejected(self) -> JiraRejectedValue:
        return JiraRejectedValue(
            field=self.clause.field,
            value=self.value,
            negated=self.clause.excludes,
            clause_values=self.clause.values,
        )

    def _is_of_the_field(self, clause: JiraConditionClause, extra: Sequence[JiraExtraField]) -> bool:
        own = next((field for field in extra if field.is_named_by(self.clause)), None)
        names = next((names for names in _ONE_FIELD if self.clause.field in names), {self.clause.field})
        return clause.field in names or (own is not None and own.is_named_by(clause))

    def _new_in(self, clause: JiraConditionClause) -> set[str]:
        """The values that did not stand at this field before."""
        return self._operands(clause).difference(
            *(self._operands(earlier) for earlier in self.beside if earlier.field == clause.field)
        )

    @classmethod
    def _operands(cls, clause: JiraConditionClause) -> set[str]:
        empty = {_EMPTY} if clause.has("empty", "null") else set()
        return {cls._folded(value) for value in cls._written_in(clause)} | empty

    @staticmethod
    def _written_in(clause: JiraConditionClause) -> list[str]:
        return [*clause.values, *(function.name for function in clause.functions)]

    @classmethod
    def _names(cls, problem: str, *texts: str) -> bool:
        """Whether one of them stands in quotes of any kind."""
        said = cls._squeezed(problem)
        return any(f"'{cls._squeezed(text)}'" in said for text in texts)

    @staticmethod
    def _squeezed(text: str) -> str:
        """Without spaces: a clause has its field so, and French puts some inside the quotes."""
        return "".join(text.casefold().translate(_ONE_QUOTE).split())

    @staticmethod
    def _folded(text: str) -> str:
        return " ".join(text.casefold().split())

    @classmethod
    def _texts_of(cls, clause: JiraConditionClause) -> list[str]:
        """Everything it asks for: words without quotes as the one text they were meant to be, and a function with its
        arguments."""
        tokens, texts, words, depth = list(clause.tokens), [], [], 0
        while tokens and (tokens[0].keyword in _BEFORE_A_VALUE or cls._begins_a_list(tokens)):
            tokens.pop(0)
        for token in tokens:
            depth += (token.is_operator("(") and bool(words)) - (token.is_operator(")") and depth > 0)
            if depth or token.kind == "word" or (token.is_operator(")") and "(" in words):
                words.append(token.value)
                continue
            texts += [" ".join(words), token.value if token.kind == "quoted" else ""]
            words = []
        spelled = [cls._spelled(text) for text in [*texts, " ".join(words)] if text]
        return [_EMPTY if text == "null" else text for text in spelled]

    @staticmethod
    def _begins_a_list(tokens: Sequence[JiraJqlToken]) -> bool:
        """The "in" of "status was In Progress" does not."""
        return tokens[0].keyword == "in" and len(tokens) > 1 and tokens[1].is_operator("(")

    @classmethod
    def _spelled(cls, text: str) -> str:
        """Capitals, spaces and hyphens between words make no difference."""
        return cls._folded(_HYPHENS.sub(" ", text))
