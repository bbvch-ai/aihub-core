# ruff: noqa: E402
from swiss_ai_hub.core.infrastructure import AihubInstrumentor  # isort: skip

AihubInstrumentor().instrument()

import asyncio

from swiss_ai_hub.core.infrastructure import enable_logging

from playground.minimal_workflow.agent_in_the_loop_workflow.worker_agent.worker_agent import WorkerAgent
from playground.minimal_workflow.agent_in_the_loop_workflow.worker_agent.worker_agent_config import WorkerAgentConfig
from playground.minimal_workflow.agent_tools_workflow.agent_asking_assistant import AgentAskingAssistant
from playground.minimal_workflow.agent_tools_workflow.agent_asking_assistant_config import AgentAskingAssistantConfig
from swiss_ai_hub.agent.runners import AgentRunner

enable_logging()


async def main():
    """The assistant and the worker it may ask, so an OpenWebUI chat can watch a model call an agent as a tool."""
    await asyncio.gather(
        AgentRunner(
            agent_type=AgentAskingAssistant, agent_config=AgentAskingAssistantConfig.as_form(), health_port=8099
        ).run_forever(),
        AgentRunner(agent_type=WorkerAgent, agent_config=WorkerAgentConfig.as_form(), health_port=8100).run_forever(),
    )


if __name__ == "__main__":
    asyncio.run(main())
