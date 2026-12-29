import logging
import re
from collections.abc import Collection, Sequence
from typing import Annotated, ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraCustomField, JiraCustomFieldKind, JiraError, JiraSearchSession

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField
from swiss_ai_hub.agent.context.run.run_context import RunContext

logger = logging.getLogger(__name__)

_KEY = "agent.jira_agent.messages"
_Kind = JiraCustomFieldKind
_SPRINT, _POINTS = "sprint", "story_points"
_ESTIMATE = "com.pyxis.greenhopper.jira:jsw-story-points"
_SEPARATORS = re.compile(r"[\s\-_]+")
_SPELLINGS = {
    "sprint": _SPRINT,
    "sprints": _SPRINT,
    "story_points": _POINTS,
    "story_point": _POINTS,
    "storypoints": _POINTS,
    "points": _POINTS,
}
_KINDS = {
    _Kind.NUMBER: "a number, also for sum_of",
    _Kind.TEXT: "a text",
    _Kind.OPTION: "a choice",
    _Kind.DATE: "a date",
    _Kind.PERSON: "a person, not for request",
}
_IN_JQL = {
    _Kind.NUMBER: "a number, e.g. {jql} > 5",
    _Kind.TEXT: 'a text, e.g. {jql} ~ "word"',
    _Kind.OPTION: 'a choice, e.g. {jql} = "value"',
    _Kind.DATE: 'a date, e.g. {jql} >= "2026-01-31"',
    _Kind.PERSON: 'a person, e.g. {jql} = "Name"',
}


class JiraExtraFields(BaseModel):
    """The fields the tools of a run can use beside those every Jira has: sprint and story points, which code finds
    without any setting, and those the administrator named. A name that does not work never stops the profile, only the
    call that uses it."""

    KEY: ClassVar[str] = "jira_agent:extra_fields"
    NOT_READ: ClassVar[str] = (
        "Jira did not hand over its list of fields, so sprint, story points and additional fields cannot be used now."
    )

    model_config = ConfigDict(frozen=True)

    sprint: Annotated[JiraSprintField | None, Field(description="None when it cannot be told, see `problems`.")] = None
    story_points: Annotated[
        JiraExtraField | None, Field(description="One or both of the fields Jira has for them; None as for `sprint`.")
    ] = None
    named: Annotated[list[JiraExtraField], Field(description="The other fields the administrator named.")] = []
    problems: Annotated[
        dict[str, str], Field(description="By a name that does not work, why, in the run's language.")
    ] = {}
    failure: Annotated[
        RefusalReason | None, Field(description="Why Jira did not hand over its list of fields; None when it did.")
    ] = None

    @classmethod
    async def read(
        cls,
        names: Annotated[Sequence[str], "What the administrator wrote"],
        session: Annotated[JiraSearchSession, "Asked for its list of fields"],
        taken: Annotated[Collection[str], "The names the tools have for the fields every Jira has"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> Self:
        """A list that cannot be read stops only the calls that need it: most questions need none of its fields."""
        try:
            fields = await session.custom_fields()
        except JiraError as failure:
            logger.warning("Jira did not hand over its list of fields: %s", failure)
            unread = [name.strip() for name in names if name.strip()]
            problems = dict.fromkeys([_SPRINT, _POINTS, *unread], t(f"{_KEY}.fields_not_read"))
            return cls(problems=problems, failure=JiraErrorReply.from_error(failure, t).reason)
        extra = cls.of(names, fields, taken, t)
        for name, problem in extra.broken.items():
            logger.warning("The additional field %r of the profile does not work: %s", name, problem)
        return extra

    @classmethod
    def of(
        cls,
        names: Annotated[Sequence[str], "What the administrator wrote: names, customfield_10046 or cf[10046]"],
        fields: Annotated[Sequence[JiraCustomField], "The custom fields the projects can use"],
        taken: Annotated[Collection[str], "The names the tools have for the fields every Jira has"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> Self:
        """The administrator's names come first: a field stored as "Story Points" or a sprint field they name is used
        instead of what code would find."""
        chosen, problems = cls._chosen(names, fields, t)
        listed = [field for found in chosen.values() for field in found]
        sprints = [field for field in listed if field.kind == _Kind.SPRINT]
        sprints = cls._once(sprints or [field for field in fields if field.kind == _Kind.SPRINT])
        points = cls._once([field for field in listed if cls._is_story_points(field)])
        points = points or [field for field in fields if cls._is_story_points(field) or cls._is_estimate(field)]
        if len(sprints) != 1:
            problems[_SPRINT] = t(f"{_KEY}.sprint_{'ambiguous' if sprints else 'missing'}")
        if not points or not cls._can_be_told_apart([field for field in points if cls._is_story_points(field)]):
            problems[_POINTS] = t(f"{_KEY}.story_points_{'ambiguous' if points else 'missing'}")
        return cls(
            sprint=None if _SPRINT in problems else JiraSprintField(name=_SPRINT, fields=sprints),
            story_points=None if _POINTS in problems else JiraExtraField(name=_POINTS, fields=points),
            named=[
                JiraExtraField(name=found[0].id if cls._plain(name) in taken else name, fields=found)
                for name, found in chosen.items()
                if found[0].kind != _Kind.SPRINT and not any(map(cls._is_story_points, found))
            ],
            problems=problems,
        )

    @classmethod
    async def load(cls, run_context: Annotated[RunContext, "The run's context"]) -> Self:
        return cls.model_validate(await run_context.get(cls.KEY, {}))

    async def keep(self, run_context: Annotated[RunContext, "The run's context"]) -> None:
        await run_context.set(self.KEY, self.model_dump(mode="json"))

    @classmethod
    def is_always_known(cls, name: Annotated[str, "As an administrator wrote it"]) -> bool:
        """A field of theirs called "Points" is another one, unless Jira stores it as "Story Points"."""
        return cls._plain(name) in (_SPRINT, _POINTS)

    @property
    def every(self) -> list[JiraExtraField]:
        """All that work."""
        return [field for field in (self.sprint, self.story_points, *self.named) if field is not None]

    @property
    def people(self) -> list[JiraExtraField]:
        return [field for field in self.named if field.kind == _Kind.PERSON]

    @property
    def broken(self) -> dict[str, str]:
        """The administrator's names that do not work, each with the reason."""
        return {name: problem for name, problem in self.problems.items() if self._plain(name) not in (_SPRINT, _POINTS)}

    @property
    def group_names(self) -> list[str]:
        """Story points are added up, not grouped by."""
        return [field.name for field in self.every if field is not self.story_points]

    def find(self, name: Annotated[str, "As a model writes it"]) -> JiraExtraField | None:
        """None for a name that no field has; one that does not work ends the call with the reason, which only an
        administrator can do something about."""
        if found := next((field for field in self.named if self._is(field, name)), None):
            return found
        plain = self._plain(name)
        for broken, problem in self.broken.items():
            if self._plain(broken) == plain:
                raise self.refused(problem)
        known = _SPELLINGS.get(plain)
        if known in self.problems:
            raise self.refused(self.problems[known])
        return getattr(self, known) if known else None

    def summed(self, name: Annotated[str | None, "The argument sum_of"]) -> JiraExtraField | None:
        if not (name or "").strip():
            return None
        found = self.find(name)
        if found is not None and found.kind == _Kind.NUMBER:
            return found
        valid = ", ".join(field.name for field in self.every if field.kind == _Kind.NUMBER) or "(no field)"
        raise JiraCallRefusedError(f"sum_of cannot be {name}. It can be: {valid}. Nothing was counted.")

    def refuse_broken_in(self, condition: Annotated[str, "A condition a model wrote"]) -> None:
        """Jira would only say that it does not know the name, or answer with a field the results cannot show."""
        asked = {clause.field for clause in JiraCondition.read(condition).clauses}
        for name, problem in self.problems.items():
            if _SEPARATORS.sub("", name.lower()) in {_SEPARATORS.sub("", field) for field in asked}:
                raise self.refused(problem)

    def refused(self, problem: Annotated[str, "Why a field does not work"]) -> JiraCallRefusedError:
        reason = self.failure or RefusalReason.INVALID_CONFIGURATION
        reply = JiraErrorReply(message=problem, reason=reason, detail="")
        return JiraCallRefusedError.from_reply(reply, f"Nothing was read. Tell the user: {problem}")

    @property
    def for_loop(self) -> str:
        """What the loop's model is told: the administrator's names only, as it always knows the other two."""
        if self.failure:
            return self.NOT_READ
        lines = [f"- {field.name}: {self._shown_name(field)}{_KINDS[field.kind]}" for field in self.named]
        broken = ", ".join(self.broken)
        return "\n".join(
            [
                *(["Additional fields, for columns, group_by and request:", *lines] if lines else []),
                *([f"Additional fields that do not work, so a call with one is refused: {broken}."] if broken else []),
            ]
        )

    @property
    def for_query(self) -> list[str]:
        """How a condition names them: never by the name, which Jira takes in one language only."""
        lines = []
        if self.sprint:
            lines.append(
                "- The running sprint: sprint in openSprints(). A sprint by its name as the request has it, without "
                'a state such as (closed): sprint = "Name". Only if the request says id: sprint = 72.'
            )
        if self.story_points:
            forms = [field.jql for field in self.story_points.fields]
            more, none = " OR ".join(f"{jql} > 5" for jql in forms), " AND ".join(f"{jql} is EMPTY" for jql in forms)
            lines.append(f"- More than 5 story points: ({more}). Without story points: ({none}).")
        for field in self.named:
            for own in field.fields:
                project = f" of {own.project}" if len(field.fields) > 1 else ""
                lines.append(
                    f"- {field.name}{project}: {self._shown_name(field)}{_IN_JQL[own.kind].format(jql=own.jql)}."
                )
        return lines

    @classmethod
    def _chosen(
        cls, names: Sequence[str], fields: Sequence[JiraCustomField], t: LocaleHandler
    ) -> tuple[dict[str, list[JiraCustomField]], dict[str, str]]:
        """The fields by the administrator's name, each field once, and why other names do not work."""
        chosen: dict[str, list[JiraCustomField]] = {}
        problems: dict[str, str] = {}
        for name in dict.fromkeys(name.strip() for name in names if name.strip()):
            found = [field for field in fields if field.is_called(name)]
            if problem := cls._problem_of(found):
                problems[name] = t(f"{_KEY}.field_{problem}", name=name)
            elif found not in chosen.values():
                chosen[name] = found
        return chosen, problems

    @classmethod
    def _problem_of(
        cls, found: Sequence[JiraCustomField]
    ) -> Literal["unknown", "ambiguous", "unsupported", "unsearchable"] | None:
        if not found:
            return "unknown"
        if not cls._can_be_told_apart(found) or len({field.kind for field in found}) > 1:
            return "ambiguous"
        if found[0].kind is None:
            return "unsupported"
        return None if all(field.searchable for field in found) else "unsearchable"

    @staticmethod
    def _can_be_told_apart(fields: Collection[JiraCustomField]) -> bool:
        """One field, or one in each of several projects."""
        owners = {field.project for field in fields}
        return len(fields) < 2 or (None not in owners and len(owners) == len(fields))

    @classmethod
    def _is_story_points(cls, field: JiraCustomField) -> bool:
        return field.kind == _Kind.NUMBER and cls._plain(field.stored_name) == _POINTS

    @staticmethod
    def _is_estimate(field: JiraCustomField) -> bool:
        return field.kind == _Kind.NUMBER and field.type == _ESTIMATE

    @staticmethod
    def _once(fields: Sequence[JiraCustomField]) -> list[JiraCustomField]:
        return list({field.id: field for field in fields}.values())

    @staticmethod
    def _shown_name(field: JiraExtraField) -> str:
        """An id does not tell a model what the field is about."""
        shown = field.fields[0].name
        return "" if shown.casefold() == field.name.casefold() else f'"{shown}", '

    @classmethod
    def _is(cls, field: JiraExtraField, name: str) -> bool:
        return cls._plain(field.name) == cls._plain(name) or any(own.is_called(name) for own in field.fields)

    @staticmethod
    def _plain(name: str) -> str:
        return _SEPARATORS.sub("_", name.strip()).casefold()
