from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraError, JiraInvalidQueryError, JiraTooManyTicketsError

from swiss_ai_hub.agent.agents.jira_agent.jira_call_record import JiraCallRecord
from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply


class JiraToolResult(BaseModel):
    """The text the model reads, and what the end of the turn must know of the call. Never an exception: the loop
    would publish its raw text."""

    model_config = ConfigDict(frozen=True)

    text: Annotated[str, Field(description="The result.")]
    record: Annotated[JiraCallRecord, Field(description="For the end of the turn.")]

    @classmethod
    def refused(cls, refusal: Annotated[JiraCallRefusedError, "Why the call selects nothing"]) -> Self:
        return cls(
            text=str(refusal),
            record=JiraCallRecord(
                failure=refusal.reason, sentence=refusal.user_sentence, always_said=refusal.always_said
            ),
        )

    @classmethod
    def failed(
        cls,
        failure: Annotated[JiraError, "What kept Jira from answering"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> Self:
        """Jira's own words stay in the log, except for epics with too many tickets, whose text names only them."""
        reply = JiraErrorReply.from_error(failure, t)
        text = reply.message
        if isinstance(failure, JiraTooManyTicketsError):
            text = (
                f"Nothing was read. {failure}"
                if failure.epics
                else f"{text} Narrow the request by project, version, type, status or dates, for a past change by "
                "change_since and change_until, or tell the user how to."
            )
        elif isinstance(failure, JiraInvalidQueryError) and failure.only_backlog_order:
            text = (
                "Nothing was listed: this Jira has no backlog order. Tell the user so, or call again with a date in "
                "sort_by."
            )
        return cls(text=text, record=JiraCallRecord(failure=reply.reason, sentence=reply.message, always_said=True))

    @classmethod
    def broken_off(cls, t: Annotated[LocaleHandler, "Translations in the run's language"]) -> Self:
        """Neither the model nor the user reads what went wrong, as it can name hosts and keys; the log has it."""
        return cls(
            text="The lookup broke off for a technical reason, and nothing was read. Call again once; if it breaks off "
            "again, tell the user so.",
            record=JiraCallRecord(
                failure=RefusalReason.SOURCE_UNAVAILABLE,
                sentence=t("agent.jira_agent.messages.lookup_broke_off"),
                always_said=True,
            ),
        )
