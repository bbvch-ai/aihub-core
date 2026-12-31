"""An event store loads a run that started before its replay through a subject matching only that run."""

from swiss_ai_hub.core.topic_managers.agents.agent_class_topic_manager import AgentClassTopicManager
from swiss_ai_hub.core.topic_managers.process.process_class_topic_manager import ProcessClassTopicManager


def test_an_agent_run_subject_narrows_the_class_control_subject_to_one_run() -> None:
    manager = AgentClassTopicManager(agent_class="RAGAgent")

    assert manager.get_subject_for_all_control_events() == "agent.RAGAgent.*.*.*.*.control_event.*.*"
    assert manager.get_subject_for_control_events_of_execution_context("run-1") == (
        "agent.RAGAgent.*.*.*.run-1.control_event.*.*"
    )


def test_a_process_walkthrough_subject_narrows_the_class_work_subject_to_one_walkthrough() -> None:
    manager = ProcessClassTopicManager(process_class="Onboarding")

    assert manager.get_subject_for_all_control_events() == "process.Onboarding.*.*.work.*.*"
    assert manager.get_subject_for_control_events_of_execution_context("walk-1") == (
        "process.Onboarding.*.walk-1.work.*.*"
    )
