from collections.abc import Sequence
from typing import Annotated, Any, ClassVar, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import (
    JiraAuthenticationError,
    JiraConfigurationError,
    JiraError,
    JiraInvalidQueryError,
    JiraMalformedAnswerError,
    JiraProjectNotFoundError,
    JiraTooManyTicketsError,
)

from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote

_KEY = "agent.jira_agent.messages"


class JiraErrorReply(BaseModel):
    """A turn without an answer: the sentence the user reads, why for a calling program, and Jira's own words.

    The user reads one sentence in their language saying what to change or who can fix it. Jira's English detail can
    name hosts, the account, the profile's fixed filter and values from any project the account sees, so it goes to
    the agent's log only.
    """

    NOTED_REASONS: ClassVar[frozenset[RefusalReason]] = frozenset(
        {RefusalReason.NO_MATCHES, RefusalReason.TOO_MANY_RESULTS, RefusalReason.SELECTION_TOO_LARGE}
    )

    message: Annotated[str, Field(description="What the user reads, in the run's language.")]
    reason: Annotated[RefusalReason, Field(description="Why there is no answer, for a calling program.")]
    detail: Annotated[str, Field(description="What went wrong in English, for the log; empty when nothing to log.")]
    notes: Annotated[
        list[JiraQueryNote], Field(description="How the query read the request, shown beside the sentence.")
    ] = []

    @classmethod
    def of(
        cls,
        key: Annotated[str, "The message key under agent.jira_agent.messages"],
        reason: Annotated[RefusalReason, "Why there is no answer"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
        detail: Annotated[str, "What went wrong, for the log"] = "",
        **values: Any,
    ) -> Self:
        return cls(message=t(f"{_KEY}.{key}", **values), reason=reason, detail=detail)

    def with_notes(self, notes: Annotated[Sequence[JiraQueryNote], "How the query read the request"]) -> Self:
        """Only a refusal about how many tickets the query selected gets them: "no ticket matches" after a dropped
        component clause would otherwise read as "no ticket has that component"."""
        if not notes or self.reason not in self.NOTED_REASONS:
            return self
        return self.model_copy(update={"notes": list(notes)})

    @classmethod
    def no_matches(
        cls,
        mandatory_filter: Annotated[str, "The profile's fixed JQL filter, empty when none is set"],
        projects: Annotated[list[str], "The projects the profile reads"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
        searched: Annotated[Sequence[str], "The words the query looked for in the tickets' text"] = (),
        restricted: Annotated[bool, "Whether the query has other conditions, which may be why nothing matches"] = False,
    ) -> Self:
        """Names the scope, so the user can tell "nothing matches" from "outside what this assistant reads". After a
        word search it also names the words: a ticket written in German is not found by an English word, and "no
        ticket matches" alone reads as if it did not exist."""
        key = "no_matches_filtered" if mandatory_filter.strip() else "no_matches"
        reply = cls.of(key, RefusalReason.NO_MATCHES, t, projects=", ".join(projects))
        if not searched:
            return reply
        words = ", ".join(f'"{word}"' for word in searched)
        hint = t(f"{_KEY}.{'no_matches_words_restricted' if restricted else 'no_matches_words'}", words=words)
        return reply.model_copy(update={"message": f"{reply.message} {hint}"})

    @classmethod
    def from_error(
        cls,
        error: Annotated[JiraError, "What kept the read from completing"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> Self:
        detail = str(error)
        match error:
            case JiraAuthenticationError():
                return cls.of("access_denied", RefusalReason.ACCESS_DENIED, t, detail)
            case JiraProjectNotFoundError(renamed_to=str() as renamed_to):
                return cls.of(
                    "project_renamed",
                    RefusalReason.INVALID_CONFIGURATION,
                    t,
                    detail,
                    project=error.project_key,
                    renamed=renamed_to,
                )
            case JiraProjectNotFoundError():
                return cls.of(
                    "project_not_found", RefusalReason.INVALID_CONFIGURATION, t, detail, project=error.project_key
                )
            case JiraInvalidQueryError(clause_index=0):
                return cls.of("invalid_filter", RefusalReason.INVALID_CONFIGURATION, t, detail)
            case JiraInvalidQueryError():
                return cls.of("invalid_query", RefusalReason.INVALID_QUERY, t, detail)
            case JiraMalformedAnswerError():
                return cls.of("malformed_answer", RefusalReason.SOURCE_ANSWER_MALFORMED, t, detail)
            case JiraTooManyTicketsError():
                return cls.of("too_many_tickets", RefusalReason.TOO_MANY_RESULTS, t, detail, limit=error.limit)
            case JiraConfigurationError():
                return cls.of("invalid_configuration", RefusalReason.INVALID_CONFIGURATION, t, detail)
            case _:
                return cls.of("jira_unavailable", RefusalReason.SOURCE_UNAVAILABLE, t, detail)
