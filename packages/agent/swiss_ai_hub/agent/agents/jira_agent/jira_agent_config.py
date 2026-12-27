import hashlib
import json
from typing import Annotated, Self

from pydantic import Field, field_validator
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.form import ChipsInput, Select, Textarea
from swiss_ai_hub.core.form.constraints import MinLen
from swiss_ai_hub.core.jira import JiraConnectionConfig

from swiss_ai_hub.agent.agents.jira_agent.jira_answer_mode import JiraAnswerMode
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_loop_config import JiraToolLoopConfig
from swiss_ai_hub.agent.capabilities.conversation.conversation_fields import ConversationFields
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_fields import ToolLoopFields
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString

_I18N = "agent.jira_agent.config"
INSTRUCTIONS_MAX_LENGTH = 8000
_LONGEST_FILTER = 500

DEFAULT_QUERY_INSTRUCTIONS = """Select the tickets the user's request is about.
- A release or version the user names is a fix version: fixVersion = "2.0".
- Use the issue types, statuses, labels and components the user mentions. "Open" means statusCategory != Done.
- When the request refers to an earlier one ("only the bugs"), keep what the earlier request selected and narrow it.
- When the request names no restriction, the condition is empty: every ticket the assistant may read."""

DEFAULT_RESPONSE_INSTRUCTIONS = """Answer the user's request from the tickets, in the language of the user's message.
- Use only what the tickets say. When they do not answer the request, say so.
- Refer to a ticket by its key, as a markdown link to its URL, e.g. [ENG-12](https://...).
- Keep the answer short and structured: a list or a table when there are several tickets."""


class JiraAgentConfig(ConversationFields, ToolLoopFields, AgentConfig):
    """A Jira connection, the projects it may read, a filter every ticket must match, and two instructions: how a
    request becomes a JQL condition, and how the tickets it selects are answered.

    The limits are deployment-fixed and live at the top level, because only top-level fields are fixed by the
    deployment: one set inside the Jira group would be whatever the stored profile says. They are bounded in the
    schema all the same, since a direct API save can set them. How many tickets and answer tokens fit is only for
    reading all tickets at once; step by step, the tool loop has limits of its own.
    """

    jira: Annotated[JiraConnectionConfig, Field(title="Jira", description="The Jira the tickets are read from.")]
    project_keys: Annotated[
        list[str] | ChipsInput | None, Field(description="Keys of the Jira projects whose tickets may be read.")
    ] = None
    mandatory_filter: Annotated[
        str | Textarea,
        Field(description="JQL every ticket must also match, whatever the request; the query model never sees it."),
    ] = ""
    answer_mode: Annotated[
        JiraAnswerMode | Select,
        Field(description="Read every matching ticket at once, or let the model look things up step by step."),
    ] = JiraAnswerMode.ALL_TICKETS
    additional_fields: Annotated[
        list[str] | ChipsInput | None,
        Field(description="Names of further Jira fields the step-by-step mode may show, group by and add up."),
    ] = None
    query_instructions: Annotated[
        str | Textarea,
        Field(description="How a request becomes a JQL condition: which fields and values to use."),
        MinLen(1),
    ] = DEFAULT_QUERY_INSTRUCTIONS
    response_instructions: Annotated[
        str | Textarea,
        Field(description="How the tickets a request selects are answered: what to write, and in which form."),
        MinLen(1),
    ] = DEFAULT_RESPONSE_INSTRUCTIONS
    tool_loop: Annotated[
        JiraToolLoopConfig, Field(description="How far the model may go step by step.", title="Tools")
    ] = JiraToolLoopConfig()
    max_tickets: Annotated[
        int,
        Field(ge=1, le=1000, description="Deployment-fixed: a selection with more tickets is refused, not cut short."),
    ] = 300
    max_answer_tokens: Annotated[
        int,
        Field(
            ge=512,
            le=65536,
            description="Deployment-fixed: the most tokens an answer may take, held to the model's own output limit. "
            "An answer that reaches it says it is incomplete.",
        ),
    ] = 16384
    max_query_attempts: Annotated[
        int,
        Field(ge=1, le=5, description="Deployment-fixed: how often a condition Jira rejects is written again."),
    ] = 3

    @field_validator("project_keys", "additional_fields", mode="before")
    @classmethod
    def _blank_means_none(cls, value: object) -> object:
        """The chips input submits an empty string once its last chip is removed."""
        return None if value == "" else value

    @field_validator("query_instructions", "response_instructions", mode="before")
    @classmethod
    def _stripped(cls, value: object) -> object:
        """Whitespace alone is no instruction, so it must not pass the length check."""
        return value.strip() if isinstance(value, str) else value

    def projects(self) -> list[str]:
        return self.project_keys if isinstance(self.project_keys, list) else []

    @property
    def shown_filter(self) -> str:
        """The fixed filter as text and prompts show it, between backticks: on one line, and never so long that Slack
        refuses the message."""
        jql = " ".join(str(self.mandatory_filter).replace("`", "'").split())
        return jql if len(jql) <= _LONGEST_FILTER else f"{jql[:_LONGEST_FILTER]}…"

    def additional_field_names(self) -> list[str]:
        named = self.additional_fields if isinstance(self.additional_fields, list) else []
        return list(dict.fromkeys(name.strip() for name in named if name.strip()))

    def boundary_fingerprint(self, account_id: Annotated[str, "Jira's id of the signed-in account"]) -> str:
        """Changes with what a profile may show: the site, the account, the projects, the filter and the additional
        fields. Results read for a chat before such a change must not reach its next answer. A new token of the same
        account changes nothing. Hashed, as neither the id nor the filter is meant to be read."""
        projects = sorted(set(self.projects()))
        fields = sorted({name.casefold() for name in self.additional_field_names()})
        boundary = [self.jira.base_url.rstrip("/"), account_id, projects, self.mandatory_filter.strip(), fields]
        return hashlib.sha256(json.dumps(boundary).encode()).hexdigest()

    def capped_jira(self) -> JiraConnectionConfig:
        return self.jira.model_copy(update={"max_tickets": self.max_tickets})

    @classmethod
    def as_form(cls) -> Self:
        base = AgentConfig.as_form()
        return cls(
            agent_id=base.agent_id,
            name=base.name,
            description=base.description,
            icon=base.icon,
            **cls.conversation_form_elements(),
            jira=JiraConnectionConfig.as_form(),
            project_keys=ChipsInput(**cls._labels("project_keys"), placeholder="ENG", required=True),
            mandatory_filter=Textarea(
                **cls._labels("mandatory_filter"), placeholder="issuetype not in subTaskIssueTypes()"
            ),
            answer_mode=Select(
                **cls._labels("answer_mode"),
                options=[
                    {"label": AgentLocaleString.from_i18n_path(f"{_I18N}.answer_mode.{mode}"), "value": mode.value}
                    for mode in JiraAnswerMode
                ],
                option_label="label",
                option_value="value",
                required=True,
            ),
            additional_fields=ChipsInput(**cls._labels("additional_fields"), placeholder="Effort"),
            query_instructions=Textarea(
                **cls._labels("query_instructions"), rows=8, auto_resize=True, max_length=INSTRUCTIONS_MAX_LENGTH
            ),
            response_instructions=Textarea(
                **cls._labels("response_instructions"), rows=8, auto_resize=True, max_length=INSTRUCTIONS_MAX_LENGTH
            ),
        )

    @staticmethod
    def _labels(field: str) -> dict[str, AgentLocaleString]:
        return {
            "label": AgentLocaleString.from_i18n_path(f"{_I18N}.{field}.label"),
            "help": AgentLocaleString.from_i18n_path(f"{_I18N}.{field}.help"),
        }
