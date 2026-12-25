import logging
from collections.abc import Sequence
from datetime import date
from typing import Annotated, ClassVar

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from llama_index.core.llms import LLM
from llama_index.core.prompts import ChatPromptTemplate
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraInvalidQueryError, JiraProject, JiraSearchSession, JiraVersion

from swiss_ai_hub.agent.agents.jira_agent.events.jira_query_written_event import JiraQueryWrittenEvent
from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_check import JiraConditionCheck
from swiss_ai_hub.agent.agents.jira_agent.jira_empty_left_out import JiraEmptyLeftOut
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_issue_type_reading import JiraIssueTypeReading
from swiss_ai_hub.agent.agents.jira_agent.jira_lost_value_error import JiraLostValueError
from swiss_ai_hub.agent.agents.jira_agent.jira_project_clause import JiraProjectClause
from swiss_ai_hub.agent.agents.jira_agent.jira_query_correction import CorrectionHeader, JiraQueryCorrection
from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote
from swiss_ai_hub.agent.agents.jira_agent.jira_query_prompt import JiraQueryPrompt
from swiss_ai_hub.agent.agents.jira_agent.jira_refused_value import JiraRefusedValue
from swiss_ai_hub.agent.agents.jira_agent.jira_rejected_value import JiraRejectedValue
from swiss_ai_hub.agent.agents.jira_agent.jira_unknown_value import JiraUnknownValue
from swiss_ai_hub.agent.agents.jira_agent.jql_reading import JqlReading
from swiss_ai_hub.agent.agents.jira_agent.jql_source import JqlSource

logger = logging.getLogger(__name__)

_KEY = "agent.jira_agent"
# The retry thought says who sent the condition back: Jira, or the agent's own check of a condition Jira would run.
_RETRY_THOUGHTS: dict[CorrectionHeader, str] = {
    "correct_query_problems": "correcting_rejected",
    "correct_local_problems": "correcting_checked",
}


class JiraQueryWriter:
    """Turns a request into a JQL condition Jira accepts within the permitted projects and the fixed filter.

    The filter is checked first and alone, so a broken filter is the admin's to fix and never sent to the model. A
    condition the model wrote and Jira rejects goes back to the model with Jira's text, a bounded number of times;
    Jira's text never reaches the chat, as it can reveal values from any project the account sees. A condition the
    user wrote is run as written or refused. A version, project or ticket key the user named that does not exist ends
    the turn, with the versions or projects that do, since a correction could only swap or drop it. A word of a
    permitted project's name ("aihub-core" for GHC "GitHub aihub-core (import)") is not such a value: the model is
    told the key it means. When the request names some of several permitted projects, the condition must restrict to
    them in one clause, checked here, since a condition the model left unrestricted reads every project. What the
    corrections did to a value the user named, each project word read and the issue types chosen for a request that
    names none travel with the condition as notes, which the user sees as fixed sentences beside the answer.
    """

    KNOWN_VERSIONS_NAMED: ClassVar[int] = 10

    def __init__(
        self,
        session: Annotated[JiraSearchSession, "A signed-in session over the permitted projects"],
        config: Annotated[JiraAgentConfig, "The profile"],
        llm: Annotated[LLM, "The query model, its output capped"],
        displayer: Annotated[EventDisplayer, "Where the condition is shown as a thought"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
        extra: Annotated[JiraExtraFields | None, "The fields a tool call can use beside those every Jira has"] = None,
    ):
        self._session = session
        self._config = config
        self._llm = llm
        self._displayer = displayer
        self._t = t
        self._extra = extra or JiraExtraFields()
        self._worded: set[str] = set()
        self._excluded: dict[str, list[str]] = {}
        self._rejections: list[JiraRejectedValue] = []
        self._refused: list[JiraRefusedValue] = []
        self._word_readings: list[JiraProjectClause] = []
        self._user_words: Sequence[str] | None = None
        self.versions: list[JiraVersion] = []
        self.replaced: list[JiraRefusedValue] = []
        """What Jira refused and the condition replaced, where no note says so."""
        self._asked_about: list[JiraProject] = []
        self._unclear: JiraQueryWrittenEvent | None = None
        """The first condition Jira accepted that went back only for not saying whether empty fields are meant."""

    async def write(
        self,
        request: Annotated[str, "The user's message"],
        earlier: Annotated[Sequence[str], "The user's earlier requests, newest first"],
        today: Annotated[date, "Today's date, for relative dates"],
        user_words: Annotated[
            Sequence[str] | None,
            "The user's own messages, newest first, when the request is a tool call a model wrote from them",
        ] = None,
    ) -> JiraQueryWrittenEvent | JiraErrorReply:
        """Raises `JiraError` for what no correction can fix: the connection, the projects or the fixed filter.

        With ``user_words`` everything is written by a model, so `JiraCallRefusedError` ends the call for a condition
        that would give a wrong number, `JiraLostValueError` for one that lost what Jira refused before, and the notes
        compare with what the user said, not with the model's wording."""
        await self._check_filter()
        self._user_words = user_words
        self._worded = set()
        self._excluded = {}
        self._rejections = []
        self._refused = []
        self._unclear = None
        self.replaced = []
        self._word_readings = []
        self.versions = await self._session.versions()
        versions = JiraQueryPrompt.newest_versions(self.versions)
        messages = JiraQueryPrompt.messages(
            self._instructions,
            self._session.project_details,
            versions,
            today,
            earlier,
            request,
            self._t,
        )
        attempts = self._config.max_query_attempts
        last_condition: str | None = None
        unresolved: JiraErrorReply | None = None
        retry_thought = "correcting_checked"
        for attempt in range(1, attempts + 1):
            if attempt > 1:
                await self._displayer.display_thought(
                    self._t(f"{_KEY}.thoughts.{retry_thought}", attempt=attempt, attempts=attempts)
                )
            try:
                reading = await self._llm.astructured_predict(JqlReading, ChatPromptTemplate(messages))
            except ValueError as unreadable:
                logger.info("The query model's answer was unreadable (attempt %d): %s", attempt, unreadable)
                messages = [*messages, self._user(self._t(f"{_KEY}.prompt.correct_format"))]
                # `unresolved` stays the last readable condition's: it is the one the refusal names, so a version Jira
                # accepted is not reported as a query Jira rejected.
                retry_thought = "correcting_unreadable"
                continue
            last_condition = reading.condition.strip()
            outcome = await self._checked(reading, attempt, [request, *(user_words or earlier)], versions)
            if not isinstance(outcome, JiraQueryCorrection):
                return self._unclear or outcome if isinstance(outcome, JiraErrorReply) else outcome
            unresolved = outcome.unresolved
            retry_thought = _RETRY_THOUGHTS[outcome.header_key]
            messages = [*messages, *self._correction(reading, outcome.problems, outcome.header_key)]
        return self._unclear or unresolved or self._gave_up(last_condition, attempts)

    @property
    def _instructions(self) -> str:
        instructions = self._config.query_instructions
        if self._user_words is None:
            return instructions
        rules = JiraQueryPrompt.step_by_step_rules(self._config.jira.deployment == "cloud", self._extra.for_query)
        return f"{instructions}\n{rules}"

    async def _check_filter(self) -> None:
        """The fixed filter alone, before any model call: a broken one is the admin's to fix, and no condition could
        repair it. Jira's verdict is kept by the session, so checking it again with each condition costs nothing."""
        if not self._config.mandatory_filter.strip():
            return
        try:
            await self._session.check([self._config.mandatory_filter])
        except JiraInvalidQueryError as invalid:
            if invalid.clause_index == 0:
                raise
            raise JiraInvalidQueryError(invalid.problems, clause_index=0) from invalid

    def _correction(self, reading: JqlReading, problems: str, header_key: str) -> list[ChatMessage]:
        """The model's own answer, then what to correct, so it sees exactly what was rejected and by whom: Jira's
        rejection, or the agent's own check of a condition Jira would run."""
        return [
            ChatMessage(role=MessageRole.ASSISTANT, content=reading.model_dump_json()),
            self._user(
                JiraQueryPrompt.paragraphs(
                    self._t(f"{_KEY}.prompt.{header_key}", problems=problems),
                    self._t(f"{_KEY}.prompt.correct_query_rule"),
                )
            ),
        ]

    def _gave_up(self, last_condition: str | None, attempts: int) -> JiraErrorReply:
        """Names the last condition the model managed to write, even when a later answer was unreadable, so the user
        sees what was tried rather than "I could not understand"."""
        if last_condition is None:
            return JiraErrorReply.of("query_unreadable", RefusalReason.INVALID_QUERY, self._t)
        return JiraErrorReply.of(
            "query_attempts_exhausted",
            RefusalReason.INVALID_QUERY,
            self._t,
            detail=f"No condition Jira accepts after {attempts} attempts; the last was: {last_condition}",
            attempts=attempts,
            condition=last_condition,
        ).model_copy(update={"condition": last_condition or ""})

    async def _checked(
        self, reading: JqlReading, attempt: int, asked: list[str], versions: list[JiraVersion]
    ) -> JiraQueryWrittenEvent | JiraErrorReply | JiraQueryCorrection:
        """The written condition, a reply ending the turn, or what the model is told to correct. An empty condition
        is the model's own whatever it is marked: it is in every message, so it cannot be a copy of the user's JQL."""
        condition = reading.condition.strip()
        source = reading.source if condition and self._user_words is None else JqlSource.GENERATED
        if self._user_words is not None:
            JiraConditionCheck.refuse_written(condition, self._extra.people)
        by_user = source == JqlSource.USER
        if by_user and not self._verbatim(condition, asked[0]):
            return JiraQueryCorrection(problems=self._t(f"{_KEY}.prompt.not_verbatim"))
        self._asked_about = JiraUnknownValue.named_projects(asked[0], condition, self._session.project_details)
        outside = JiraUnknownValue.outside_projects(condition, self._session.project_details)
        missing = JiraUnknownValue.missing_versions(condition, versions)
        names = [version.name for version in versions]
        named = JiraUnknownValue.first_named([*outside, *missing], asked, names)
        if named is not None:
            return self._unknown(named, versions, f"The condition names {named.kind} {named.value}.")
        corrected = None if by_user else self._project_outcome(condition, asked[0])
        if corrected is not None:
            return corrected
        if outside:
            projects = JiraQueryPrompt.named_projects(self._session.project_details)
            return JiraQueryCorrection(problems=self._t(f"{_KEY}.prompt.project_outside", projects=projects))
        missing_ticket = await self._session.first_missing_ticket(JiraUnknownValue.named_tickets(condition, asked))
        if missing_ticket is not None:
            ticket = JiraUnknownValue(kind="ticket", value=missing_ticket)
            return self._unknown(ticket, versions, f"Jira knows no ticket {ticket.value} the account may read.")
        try:
            await self._session.check([self._config.mandatory_filter, condition])
        except JiraInvalidQueryError as invalid:
            if invalid.clause_index == 0:
                raise
            return self._rejected(invalid, condition, by_user, asked, versions)
        selected = [] if by_user else JiraUnknownValue.missing_selected_versions(condition, versions)
        if selected:
            self._remember_refused(condition, [f"'{version.value}'" for version in selected])
            return self._versions_missing(selected, versions)
        if self._user_words is not None and (loose := JiraEmptyLeftOut.lacks_brackets(condition, self._extra)):
            return JiraQueryCorrection(problems=self._t(f"{_KEY}.prompt.empty_unclear", fields=", ".join(loose)))
        if self._unclear and not JiraEmptyLeftOut.keeps_all(self._unclear.condition, condition, self._extra):
            return self._unclear
        unclear = [] if self._user_words is None else [*JiraEmptyLeftOut.fields(condition, self._extra)]
        goes_back = bool(unclear) and attempt < self._config.max_query_attempts
        if not (goes_back and self._unclear):
            notes = [] if by_user else self._notes(condition, asked)
            self._stop_at_a_lost_value(condition, notes)
            await self._show(condition)
            written = JiraQueryWrittenEvent(condition=condition, source=source, attempts=attempt, notes=notes)
            if not goes_back:
                return written
            self._unclear = written
        return JiraQueryCorrection(problems=self._t(f"{_KEY}.prompt.empty_unclear", fields=", ".join(unclear)))

    def _stop_at_a_lost_value(self, condition: str, notes: Sequence[JiraQueryNote]) -> None:
        """Only in a tool call, whose number nobody can check against the tickets. Where something else took the place
        of a refused value, maybe something wider, the user must read it, unless a note says it already."""
        extra = self._extra.every
        as_project = {value.casefold() for note in notes if note.kind == "value_is_project" for value in note.values}
        noted = {text.casefold() for note in notes for text in (*note.values, note.field if not note.values else "")}
        for refused in self._refused:
            if refused.value.casefold() not in as_project and refused.is_lost_in(condition, extra):
                raise JiraLostValueError(refused)
        self.replaced = [
            refused
            for refused in self._refused
            if (refused.value or refused.clause.field).casefold() not in noted
            and not refused.is_kept_in(condition, extra)
        ]

    def _notes(self, condition: str, asked: list[str]) -> list[JiraQueryNote]:
        """The issue types a rejection's note already names are not named again."""
        projects = self._session.project_details
        rejections = [*self._rejections, *self._refused_in_other_words(condition, asked)]
        notes = [
            *JiraQueryNote.for_rejections(rejections, condition, projects),
            *JiraQueryNote.for_word_readings(self._word_readings, projects),
        ]
        covered = [
            issue_type
            for note in notes
            if note.field.casefold() in ("issuetype", "type")
            for issue_type in [*note.values, *note.used]
        ]
        said = list(self._user_words) if self._user_words else asked
        read = JiraIssueTypeReading.unnamed(condition, said[0], said[1:], projects, covered)
        return [*notes, read] if read is not None else notes

    def _project_outcome(self, condition: str, request: str) -> JiraQueryCorrection | None:
        """A project clause naming a permitted project by a word of its name is corrected to the keys it means. Then,
        when the request names some of several permitted projects, the condition must restrict to them: the keys it
        writes outside ticket keys and does not exclude, and the projects its words were read as on any attempt."""
        projects = self._session.project_details
        clauses = JiraUnknownValue.word_clauses(condition, projects)
        self._remember(clauses)
        if clauses:
            return self._word_correction(clauses)
        lost = self._excluded.keys() - JiraUnknownValue.excluded_keys(condition, projects)
        if lost:
            return self._exclusion_lost(lost)
        requested = JiraUnknownValue.named_in_request(request, condition, projects) | self._worded
        if not requested or requested >= {project.key for project in projects}:
            return None
        if JiraUnknownValue.restricts_to(condition, requested, projects):
            return None
        keys = self._in_order(requested)
        return JiraQueryCorrection(
            problems=self._t(f"{_KEY}.prompt.project_restrict", keys=", ".join(keys)),
            unresolved=self._unresolved(keys, keys, "The condition never restricted to the projects named."),
        )

    def _remember(self, clauses: list[JiraProjectClause]) -> None:
        """The projects each word was read as, included or excluded, so a later attempt cannot lose an exclusion,
        e.g. by writing `NOT project not in ("GHC")` for `NOT project = "aihub-core"`, which includes GHC. A word
        meaning every permitted project ("github") is not remembered for that check, since it would turn it off, but
        the answer still says how it was read."""
        everyone = {project.key for project in self._session.project_details}
        for clause in clauses:
            if not clause.negated:
                self._word_readings.append(clause)
                if set(clause.keys) < everyone:
                    self._worded |= set(clause.keys)
                continue
            for key in clause.keys:
                self._excluded[key] = list(dict.fromkeys([*self._excluded.get(key, []), *clause.words]))

    def _exclusion_lost(self, lost: set[str]) -> JiraQueryCorrection:
        keys = self._in_order(lost)
        words = list(dict.fromkeys(word for key in keys for word in self._excluded[key]))
        quoted = ", ".join(f'"{key}"' for key in keys)
        return JiraQueryCorrection(
            problems=self._t(f"{_KEY}.prompt.project_exclusion_lost", keys=quoted),
            unresolved=self._unresolved(words, keys, "The condition no longer excluded the projects named."),
        )

    def _word_correction(
        self, clauses: list[JiraProjectClause], header_key: CorrectionHeader = "correct_local_problems"
    ) -> JiraQueryCorrection:
        everyone = {project.key for project in self._session.project_details}
        lines = []
        for clause in clauses:
            words = ", ".join(f'"{word}"' for word in clause.words)
            keys = ", ".join(f'"{key}"' for key in clause.keys)
            if clause.under_negation:
                operator = "project in" if clause.negated else "project not in"
                replacement = f"{operator} ({keys})"
                lines.append(self._t(f"{_KEY}.prompt.project_word_under_not", replacement=replacement, words=words))
            elif clause.negated:
                lines.append(self._t(f"{_KEY}.prompt.project_word_negated", keys=keys, words=words))
            elif set(clause.keys) >= everyone:
                projects = JiraQueryPrompt.named_projects(self._session.project_details)
                lines.append(self._t(f"{_KEY}.prompt.project_word_only", projects=projects, words=words))
            else:
                lines.append(self._t(f"{_KEY}.prompt.project_word_some", keys=keys, words=words))
        words = [word for clause in clauses for word in clause.words]
        keys = self._in_order({key for clause in clauses for key in clause.keys})
        return JiraQueryCorrection(
            problems="\n".join(lines),
            header_key=header_key,
            unresolved=self._unresolved(words, keys, "The condition kept naming a project by a word of its name."),
        )

    def _unresolved(self, requested: list[str], keys: list[str], detail: str) -> JiraErrorReply:
        return JiraErrorReply.of(
            "project_word_unresolved",
            RefusalReason.INVALID_QUERY,
            self._t,
            detail,
            requested=", ".join(requested),
            keys=", ".join(keys),
        )

    def _in_order(self, keys: set[str]) -> list[str]:
        return [project.key for project in self._session.project_details if project.key in keys]

    def _rejected(
        self,
        invalid: JiraInvalidQueryError,
        condition: str,
        by_user: bool,
        asked: list[str],
        versions: list[JiraVersion],
    ) -> JiraErrorReply | JiraQueryCorrection:
        detail = "; ".join(invalid.problems)
        if not by_user:
            rejected = JiraUnknownValue.rejected_values(invalid.problems, condition)
            self._rejections.extend(value for value in rejected if value.named_in(asked))
        unknown = JiraUnknownValue.in_problems(invalid.problems)
        word = self._jira_named_word(unknown, condition) if not by_user else None
        if word is not None:
            logger.info("Jira knows no project %r, a word of a permitted project's name: %s", unknown, detail)
            return self._word_correction([word], "correct_query_problems")
        if unknown is not None and unknown.named_in(asked, [version.name for version in versions]):
            return self._unknown(unknown, versions, detail)
        if by_user:
            return JiraErrorReply.of(
                self._user_condition_key(invalid), RefusalReason.INVALID_QUERY, self._t, detail, condition=condition
            )
        if invalid.clause_index is None:
            logger.info("The condition is valid alone but not combined: %s", detail)
            return JiraQueryCorrection(
                problems=self._t(f"{_KEY}.prompt.combination_invalid"), header_key="correct_query_problems"
            )
        logger.info("Jira rejected the condition %r: %s", condition, detail)
        self._remember_refused(condition, invalid.problems)
        return JiraQueryCorrection(problems="\n".join(invalid.problems), header_key="correct_query_problems")

    def _remember_refused(self, condition: str, problems: Sequence[str]) -> None:
        if self._user_words is not None:
            self._refused += JiraRefusedValue.all_in(condition, problems)

    def _refused_in_other_words(self, condition: str, asked: list[str]) -> list[JiraRejectedValue]:
        """What the user named and Jira refused in words `JiraUnknownValue` does not read, such as a sprint. Not a
        value that was only written wrongly: of `sprint = Sprint 9` without quotes Jira refuses the 9."""
        read = {rejection.value.casefold() for rejection in self._rejections}
        return [
            rejection
            for refused in self._refused
            if refused.value
            and refused.value.casefold() not in read
            and (rejection := refused.as_rejected).named_in(asked)
            and not refused.is_kept_in(condition, self._extra.every)
        ]

    def _versions_missing(self, missing: list[JiraUnknownValue], versions: list[JiraVersion]) -> JiraQueryCorrection:
        """Versions the model wrote that the permitted projects do not have, sent back once Jira accepted them: Jira
        accepts a version any project the account sees has, and the permitted projects would then show no tickets.
        Asked after Jira, so a version Jira rejects is corrected with Jira's own words, as before. Should the model keep
        writing one, the turn ends naming the versions there are: Jira accepted the query, so "no query Jira accepts"
        would be untrue."""
        written = ", ".join(f'"{value}"' for value in dict.fromkeys(value.value for value in missing))
        logger.info("The condition names versions the permitted projects do not have: %s", written)
        unresolved = self._unknown(missing[0], versions, f"The condition kept naming version {missing[0].value}.")
        return JiraQueryCorrection(
            problems=self._t(f"{_KEY}.prompt.version_missing", versions=written), unresolved=unresolved
        )

    def _jira_named_word(self, unknown: JiraUnknownValue | None, condition: str) -> JiraProjectClause | None:
        """A project Jira says does not exist that is a word of a permitted project's name, read the way a clause
        the agent recognises itself is, so the turn gets the same correction instead of a refusal."""
        projects = self._session.project_details
        if (
            unknown is None
            or unknown.kind != "project"
            or not JiraUnknownValue.is_project_word(unknown.value, projects)
        ):
            return None
        keys = JiraUnknownValue.project_keys(unknown.value, projects)
        negated = JiraUnknownValue.in_negated_clause(unknown.value, condition)
        clause = JiraProjectClause(written=unknown.value, negated=negated, words=[unknown.value], keys=keys)
        self._remember([clause])
        return clause

    def _unknown(self, unknown: JiraUnknownValue, versions: list[JiraVersion], detail: str) -> JiraErrorReply:
        projects = ", ".join(self._session.projects)
        named = self._readable(self._session.project_details)
        if unknown.kind == "ticket":
            return JiraErrorReply.of(
                "unknown_ticket",
                RefusalReason.UNKNOWN_VALUE,
                self._t,
                detail,
                requested=unknown.value,
                projects=projects,
            )
        if unknown.kind == "project":
            return JiraErrorReply.of(
                "unknown_project",
                RefusalReason.UNKNOWN_VALUE,
                self._t,
                detail,
                requested=unknown.value,
                projects=named,
            )
        projects = ", ".join(project.key for project in self._asked_about)
        known = self._known_versions(versions)
        if not known:
            return JiraErrorReply.of(
                "unknown_version_none",
                RefusalReason.UNKNOWN_VALUE,
                self._t,
                detail,
                requested=unknown.value,
                projects=projects,
            )
        return JiraErrorReply.of(
            "unknown_version",
            RefusalReason.UNKNOWN_VALUE,
            self._t,
            detail,
            requested=unknown.value,
            projects=projects,
            known=known,
        )

    def _known_versions(self, versions: Sequence[JiraVersion]) -> str:
        """Of the projects asked about only: another project's versions are no answer. With several projects each has
        its key beside it."""
        keys = [project.key for project in self._asked_about]
        owners: dict[str, list[str]] = {}
        for version in versions:
            if version.project in keys and not version.archived:
                owners.setdefault(version.name, []).append(version.project)
        names = [
            f"{name} ({', '.join(key for key in keys if key in projects)})" if len(keys) > 1 else name
            for name, projects in owners.items()
        ]
        hidden = len(names) - self.KNOWN_VERSIONS_NAMED
        shown = ", ".join(names[: self.KNOWN_VERSIONS_NAMED])
        return self._t(f"{_KEY}.messages.and_more", listed=shown, count=hidden) if hidden > 0 else shown

    async def _show(self, condition: str) -> None:
        if condition:
            thought = self._t(f"{_KEY}.thoughts.condition", condition=condition)
        else:
            thought = self._t(f"{_KEY}.thoughts.condition_empty", projects=", ".join(self._session.projects))
        await self._displayer.display_thought(thought)

    @staticmethod
    def _readable(projects: Sequence[JiraProject]) -> str:
        """Each key with its name, e.g. GHC (GitHub aihub-core (import)), so the user can tell what the key reads."""
        return ", ".join(
            project.key if project.name == project.key else f"{project.key} ({project.name})" for project in projects
        )

    @staticmethod
    def _user_condition_key(invalid: JiraInvalidQueryError) -> str:
        if any("ORDER BY" in problem for problem in invalid.problems):
            return "order_by_in_condition"
        return "invalid_condition" if invalid.clause_index == 1 else "invalid_combination"

    @staticmethod
    def _verbatim(condition: str, request: str) -> bool:
        return " ".join(condition.split()) in " ".join(request.split())

    @staticmethod
    def _user(content: str) -> ChatMessage:
        return ChatMessage(role=MessageRole.USER, content=content)
