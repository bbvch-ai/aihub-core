from typing import Annotated, Literal

from pydantic import BaseModel, Field

from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply

CorrectionHeader = Literal["correct_local_problems", "correct_query_problems"]


class JiraQueryCorrection(BaseModel):
    """What the query model is told to change in its condition, and how the turn ends should the attempts run out on
    this very problem."""

    problems: Annotated[str, Field(description="What to change, in the run's language or as Jira wrote it.")]
    header_key: Annotated[
        CorrectionHeader,
        Field(
            description="The prompt key introducing it: correct_local_problems for the agent's own checks, "
            "correct_query_problems for Jira's rejection."
        ),
    ] = "correct_local_problems"
    unresolved: Annotated[
        JiraErrorReply | None,
        Field(description="The reply ending the turn when the last attempt still has this problem, if not the usual."),
    ] = None
