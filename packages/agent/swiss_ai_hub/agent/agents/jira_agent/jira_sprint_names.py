import re
from collections.abc import Sequence
from typing import Annotated, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraJql, JiraSearchSession, JiraSprint, JiraTooManyTicketsError

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_selection import JiraSprintSelection

_KEY = "agent.jira_agent.messages"
_ID = r"(?<![^\W_])(?:ids?|identifiants?|identificativ[oi])(?![^\W_])"
_UP_TO_THE_NUMBER = (
    r"""(?:[\s:=#,&/()"'-]|\d++|\b(?:is|number|numbers|and|or|ist|nummer|nr|und|oder|est|et|ou|è|e|o)\b)*"""
)


class JiraSprintNames(BaseModel):
    """Which sprints the names in a condition a model wrote stand for. Jira finds every sprint whose name contains the
    text, without a sign of it, so "Sprint 1" would also count "Sprint 10". Code looks up which sprint is meant and
    writes its id into the condition instead."""

    MOST_NAMED: ClassVar[int] = 10

    model_config = ConfigDict(frozen=True)

    condition: Annotated[str, Field(description="The condition, with ids in place of the names that were found.")]
    names: Annotated[dict[str, str], Field(description="By id, the name of each sprint found.")] = {}
    lines: Annotated[list[str], Field(description="Which sprint each name means, for the result.")] = []
    told: Annotated[
        list[str], Field(description="What the user must know: a longer name was taken, in their language.")
    ] = []

    @classmethod
    async def settled(
        cls,
        condition: Annotated[str, "A condition a model wrote and Jira accepts"],
        user_words: Annotated[Sequence[str], "What the user wrote, never what a model made of it"],
        field: Annotated[JiraSprintField, "The sprint field"],
        profile_filter: Annotated[str, "The profile's fixed filter: no sprint outside it is ever named"],
        session: Annotated[JiraSearchSession, "A signed-in session"],
        limit: Annotated[int, "The most tickets read for a name"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> Self:
        """One small search for each name, which loads nothing but the sprints of its tickets."""
        clauses = [
            clause
            for clause in JiraCondition.read(condition).clauses
            if field.is_named_by(clause) and not clause.about_the_past
        ]
        written = {cls._plain(value): " ".join(value.split()) for clause in clauses for value in clause.values}
        cls._refuse_bare_numbers(list(written.values()), user_words)
        meant: dict[str, list[JiraSprint]] = {}
        told = []
        for plain, name in written.items():
            if not plain or name.isdecimal():
                continue
            there = await cls._with_this_text(name, field, profile_filter, session, limit, t)
            if not there:
                continue
            meant[plain] = cls._meant_by(name, there, t)
            whole = " ".join(meant[plain][0].name.split())
            if plain != cls._plain(whole):
                told.append(t(f"{_KEY}.sprint_longer_name", name=name, sprint=whole))
        return cls(
            condition=cls._with_ids(condition, clauses, meant),
            names={str(sprint.id): " ".join(sprint.name.split()) for found in meant.values() for sprint in found},
            lines=[
                f"{written[plain]} means: {', '.join(field.labels(found).values())}." for plain, found in meant.items()
            ],
            told=told,
        )

    @staticmethod
    def _plain(name: str) -> str:
        return JiraSprintSelection.one_spaced(name)

    @staticmethod
    def _refuse_bare_numbers(values: Sequence[str], user_words: Sequence[str]) -> None:
        """For "sprint 12" a model may write `sprint = 12`, which is the sprint with that id: another one. Nothing here
        may offer the id, or the model says it is one."""
        for number in values:
            if not number.isdecimal():
                continue
            named = re.compile(rf"{_ID}{_UP_TO_THE_NUMBER}(?<!\d){number}(?!\w)", re.IGNORECASE)
            if not any(named.search(text) for text in user_words):
                raise JiraCallRefusedError(
                    f"Nothing was selected: {number} alone is not the name of a sprint. Give the whole name, such as "
                    f"Sprint {number}, or ask the user which sprint they mean."
                )

    @classmethod
    async def _with_this_text(
        cls,
        name: str,
        field: JiraSprintField,
        profile_filter: str,
        session: JiraSearchSession,
        limit: int,
        t: LocaleHandler,
    ) -> list[JiraSprint]:
        """The tickets carry their other sprints too, which are no candidates."""
        try:
            tickets = await session.overviews(
                [profile_filter, f"{field.fields[0].jql} = {JiraJql.string_literal(name)}"],
                [],
                limit=limit,
                custom_fields=field.fields,
            )
        except JiraTooManyTicketsError as too_many:
            raise JiraCallRefusedError.from_reply(
                JiraErrorReply.from_error(too_many, t),
                f'Nothing was selected: more than {limit} tickets are in sprints whose name contains "{name}", too '
                "many to tell which one is meant. Give the whole name of the sprint.",
            ) from too_many
        return [sprint for sprint in field.among(tickets) if cls._plain(name) in cls._plain(sprint.name)]

    @classmethod
    def _meant_by(cls, name: str, there: Sequence[JiraSprint], t: LocaleHandler) -> list[JiraSprint]:
        """The sprints called exactly that, two if two teams each have one; else the only name in which the text stands
        on its own. "Sprint 1" stands on its own in "ENG Sprint 1", never in "Sprint 10"."""
        text = cls._plain(name)
        by_name: dict[str, list[JiraSprint]] = {}
        for sprint in there:
            by_name.setdefault(cls._plain(sprint.name), []).append(sprint)
        if text in by_name:
            return by_name[text]
        on_its_own = re.compile(rf"(?<![^\W_]){re.escape(text)}(?![^\W_])")
        fitting = [longer for longer in by_name if on_its_own.search(longer)]
        if len(fitting) == 1:
            return by_name[fitting[0]]
        names = [" ".join(by_name[longer][0].name.split()) for longer in fitting or by_name]
        more = f" (+{len(names) - cls.MOST_NAMED})" if len(names) > cls.MOST_NAMED else ""
        listed = f"{', '.join(names[: cls.MOST_NAMED])}{more}"
        raise JiraCallRefusedError(
            f'Nothing was selected: no ticket is visible in a sprint called exactly "{name}", and it is not '
            f"clear which one is meant. Sprints with this text in their name: {listed}. Call again with one of these "
            "names in full, or ask the user which one they mean.",
            RefusalReason.UNKNOWN_VALUE,
            t(f"{_KEY}.sprint_unclear", name=name, sprints=listed),
        )

    @classmethod
    def _with_ids(
        cls, condition: str, clauses: Sequence[JiraConditionClause], meant: dict[str, list[JiraSprint]]
    ) -> str:
        """`sprint = "Sprint 1"` becomes `sprint = 71`, or `sprint in (71, 75)` for two of that name. From the end, so
        that the places further on stay right."""
        changes: list[tuple[int, int, str]] = []
        for clause in clauses:
            operator = next((token for token in clause.tokens if token.is_operator("=", "!=")), None)
            for token in clause.value_tokens:
                found = meant.get(cls._plain(token.value), [])
                ids = ", ".join(str(sprint_id) for sprint_id in sorted(sprint.id for sprint in found))
                if len(found) > 1 and operator is not None:
                    start = len(condition[: operator.start].rstrip())
                    changes.append((start, token.end, f" {'in' if operator.text == '=' else 'not in'} ({ids})"))
                elif found:
                    changes.append((token.start, token.end, ids))
        for start, end, text in sorted(changes, reverse=True):
            condition = f"{condition[:start]}{text}{condition[end:]}"
        return condition
