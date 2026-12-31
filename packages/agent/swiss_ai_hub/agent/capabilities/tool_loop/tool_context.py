from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, SkipValidation
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.auth import AccessChecker, UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import KnowledgeReference, UserUploadedFile
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.rpc import CallableAgentsClient
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.context.run.run_context import RunContext


class ToolContext(BaseModel):
    """What a tool may use: the run's config, user and display channel, and what the user sent with the message."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    agent_config: Annotated[AgentConfig, Field(description="The run's config, for values a tool binds from it.")]
    displayer: Annotated[EventDisplayer, Field(description="Shows what the tool does as it runs.")]
    t: Annotated[LocaleHandler, Field(description="The run's locale.")]
    user: Annotated[UserIdentity | None, Field(description="The asking user; none on a run without one.")] = None
    access: Annotated[AccessChecker | None, Field(description="The asking user's access rules.")] = None
    user_text: Annotated[
        str,
        Field(
            description="Everything the user wrote in the conversation, so a tool can tell the user's own words from "
            "the model's."
        ),
    ] = ""
    files: Annotated[list[UserUploadedFile], Field(description="The files attached to the message.")] = []
    knowledge_references: Annotated[
        list[KnowledgeReference], Field(description="The collections the user referenced on the message.")
    ] = []
    web_references: Annotated[
        list[str], Field(description="The web pages the message links, pasted or referenced with #.")
    ] = []
    cite_sources: Annotated[
        bool, Field(description="Whether the model cites what the tools return, so tools name the ids to cite.")
    ] = True
    topic: Annotated[
        AgentInstanceTopic | None,
        Field(description="The run's agent and thread, for tools that keep per-thread state."),
    ] = None
    callable_agents: Annotated[
        SkipValidation[CallableAgentsClient | None],
        Field(description="Lists the online agents, for the tools that call other agents."),
    ] = None
    run_context: Annotated[
        SkipValidation[RunContext | None],
        Field(
            description="The run's context, where a tool family keeps what it offered for its calls to find; its "
            "store also reaches the thread's, for tools that find what an earlier turn made."
        ),
    ] = None
    unreachable_tools: Annotated[
        list[str],
        Field(description="Tools left out because the service behind them did not answer, reported to the model."),
    ] = []
