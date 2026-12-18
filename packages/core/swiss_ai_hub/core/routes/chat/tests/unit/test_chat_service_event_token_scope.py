"""The response of a run reaches an API token only with the events of agents within its scope.

A post answers with every event of the run's display, which a sub-agent the run delegates to shares by default.
"""

import pytest

from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.routes.chat.chat_service import ChatService
from swiss_ai_hub.core.topics.agents.agent_instance_topic import AgentInstanceTopic

HR_BOT_SCOPE = ["aihub.user.service.agent", "aihub.user.agent.RAGAgent.hr-bot"]


def _topic(agent_class: str, agent_id: str) -> AgentInstanceTopic:
    return AgentInstanceTopic(
        agent_class=agent_class,
        agent_id=agent_id,
        thread_id="t1",
        display_id="d1",
        run_id="r1",
        event_type="display_event",
        event_name="ChunkEvent",
        event_id="e1",
    )


@pytest.mark.parametrize(
    ("agent", "scope", "reaches"),
    [
        (("RAGAgent", "hr-bot"), HR_BOT_SCOPE, True),
        (("RAGAgent", "finance-bot"), HR_BOT_SCOPE, False),
        (("RAGAgent", "finance-bot"), None, True),
        (("RAGAgent", "finance-bot"), ["aihub.admin.>"], True),
        ((PersistedAgentEventEntity.USER_AGENT_CLASS, "member-id"), HR_BOT_SCOPE, True),
    ],
    ids=["agent-in-scope", "sub-agent-outside-scope", "no-scope", "full-access", "members-own-message"],
)
def test_an_event_reaches_the_token_only_from_an_agent_within_its_scope(
    agent: tuple[str, str], scope: list[str] | None, reaches: bool
) -> None:
    assert ChatService.event_within_token_scope(_topic(*agent), scope) is reaches
