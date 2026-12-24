"""A run started with a scoped API token stays within the scope in every run it delegates to (#2653).

Driven through a real `AgentDispatcher` with its brokers and stores mocked, because what is under test is the user the
dispatcher hands a delegated run and the delegated starts it refuses, not NATS or Valkey.
"""

from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from nats.js import JetStreamContext
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.events.agent import (
    AgentDelegation,
    AgentInTheLoop,
    AgentInTheLoopExceptionEvent,
    AgentInTheLoopResponseEvent,
    ExceptionEvent,
    StartEvent,
    StopEvent,
)
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.topic_managers import AgentClassTopicManager
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.dispatchers.agent_dispatcher import AgentDispatcher
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler
from swiss_ai_hub.agent.workflow.decorators.step import step

HR_BOT_SCOPE = ["aihub.user.service.agent", "aihub.user.agent._ScopedAgent.hr-bot"]


class _ScopedAgent(Agent):
    @step()
    async def answer_step(self, event: StartEvent) -> StopEvent:
        return StopEvent()


def _topic(agent_id: str = "hr-bot", run_id: str = "run") -> AgentInstanceTopic:
    return AgentInstanceTopic(
        agent_class="_ScopedAgent",
        agent_id=agent_id,
        thread_id="thread",
        display_id="display",
        run_id=run_id,
        event_type="control_event",
        event_name="StartEvent",
        event_id="event",
    )


def _user(token_scope: list[str] | None, user_id: str = "alice") -> UserIdentity:
    return UserIdentity(id=user_id, name=user_id, email=f"{user_id}@example.com", roles=[], token_scope=token_scope)


def _redis() -> Mock:
    data: dict[str, bytes] = {}
    redis = Mock()

    async def get(key):
        return data.get(key)

    async def set(key, value, **_):
        data[key] = value.encode() if isinstance(value, str) else value
        return True

    redis.get, redis.set = get, set
    return redis


def _config(agent_id: str) -> dict:
    return AgentConfig(agent_id=agent_id, name=LocaleString(en="HR"), description=LocaleString(en="HR")).model_dump()


@pytest.fixture
def dispatcher() -> AgentDispatcher:
    topic_manager = Mock(spec=AgentClassTopicManager)
    topic_manager.get_stream = Mock(return_value=("stream", "agent._ScopedAgent.*"))
    topic_manager.agent_class = "_ScopedAgent"
    dispatcher = AgentDispatcher(
        agent=_ScopedAgent,
        agent_config=AgentConfig(agent_id="hr-bot", name=LocaleString(en="HR"), description=LocaleString(en="HR")),
        nc=Mock(),
        js=Mock(spec=JetStreamContext),
        redis=_redis(),
        topic_manager=topic_manager,
        locale_handler=Mock(spec=AgentLocaleHandler),
    )
    dispatcher.step_store = Mock(
        is_execution_context_crashed=AsyncMock(return_value=False),
        is_execution_context_completed=AsyncMock(return_value=False),
    )
    dispatcher.in_the_loop_deadlines = Mock(
        settles=AsyncMock(return_value=True), arm=AsyncMock(return_value=None), cancel_answered=AsyncMock()
    )
    dispatcher.agent_run_tracer = Mock(
        trace_run_start=AsyncMock(), start_aitl_wrapper_span=AsyncMock(), close_aitl_wrapper_span=MagicMock()
    )
    dispatcher.js_publisher = Mock(publish_event=AsyncMock())
    dispatcher.publish_event = AsyncMock()
    dispatcher._config_client = Mock(fetch_config=AsyncMock(side_effect=_config_for))
    dispatcher._trigger_ready_steps = AsyncMock()
    return dispatcher


async def _config_for(agent_class: str, agent_id: str) -> dict:
    return _config(agent_id)


def _delegated_start(user: UserIdentity | None) -> StartEvent:
    return StartEvent(
        user=user,
        delegated_by=AgentDelegation(
            caller=_topic(agent_id="assistant", run_id="caller-run"),
            request_event_id="request",
            depth=1,
            response_event_names=AgentInTheLoopResponseEvent.parent_event_names_from_class(),
            exception_event_names=AgentInTheLoopExceptionEvent.parent_event_names_from_class(),
        ),
    )


async def _handle(dispatcher: AgentDispatcher, event: StartEvent, topic: AgentInstanceTopic) -> None:
    with patch("swiss_ai_hub.core.dispatcher.base_dispatcher.BaseDispatcher.handle_event", AsyncMock()):
        await dispatcher.handle_event(event, topic)


async def _delegate(dispatcher: AgentDispatcher, run_user: UserIdentity | None, step_user: UserIdentity | None):
    caller = _topic(agent_id="assistant", run_id="caller-run")
    if run_user is not None:
        await RunContext.for_topic(dispatcher.redis, caller).set("user", run_user.model_dump(mode="json"))
    request = AgentInTheLoop.invoke(agent_class="RAGAgent", agent_id="rag", start_event=StartEvent(user=step_user))

    await dispatcher.trigger_agent_in_the_loop(request, caller)

    return dispatcher.js_publisher.publish_event.await_args.args[0]


async def _delegate_twice(dispatcher: AgentDispatcher, target_agent_id: str) -> StartEvent:
    """A scoped run delegates to hr-bot, and hr-bot to the target, as the target receives it off the wire."""
    hr_bot = _topic(agent_id="hr-bot", run_id="hr-run")
    await _handle(dispatcher, _delegated_start(_user(HR_BOT_SCOPE)), hr_bot)
    request = AgentInTheLoop.invoke(
        agent_class="_ScopedAgent",
        agent_id=target_agent_id,
        start_event=StartEvent(user=_user(None, user_id="someone-else")),
    )

    await dispatcher.trigger_agent_in_the_loop(request, hr_bot)

    published = dispatcher.js_publisher.publish_event.await_args.args[0]
    return StartEvent.model_validate(published.model_dump(mode="json"))


class TestTheDelegatedRunInheritsTheScope:
    @pytest.mark.asyncio
    async def test_a_scoped_run_hands_its_own_user_whatever_the_step_put_on_the_start(self, dispatcher) -> None:
        published = await _delegate(dispatcher, _user(HR_BOT_SCOPE), step_user=_user(None, user_id="someone-else"))

        assert published.user.id == "alice"
        assert published.user.token_scope == HR_BOT_SCOPE

    @pytest.mark.asyncio
    async def test_a_scoped_run_hands_its_user_to_a_start_the_step_left_without_one(self, dispatcher) -> None:
        published = await _delegate(dispatcher, _user(HR_BOT_SCOPE), step_user=None)

        assert published.user.token_scope == HR_BOT_SCOPE

    @pytest.mark.asyncio
    async def test_an_unscoped_run_leaves_the_start_as_the_step_built_it(self, dispatcher) -> None:
        published = await _delegate(dispatcher, _user(None), step_user=None)

        assert published.user is None

    @pytest.mark.asyncio
    async def test_a_run_without_a_user_leaves_the_start_as_the_step_built_it(self, dispatcher) -> None:
        published = await _delegate(dispatcher, None, step_user=_user(None, user_id="someone-else"))

        assert published.user.id == "someone-else"


class TestADelegatedStartOutsideTheScopeIsRefused:
    @pytest.mark.asyncio
    async def test_it_fails_before_its_config_is_fetched_and_names_the_agent(self, dispatcher) -> None:
        topic = _topic(agent_id="finance-bot")

        await _handle(dispatcher, _delegated_start(_user(HR_BOT_SCOPE)), topic)

        dispatcher._config_client.fetch_config.assert_not_awaited()
        dispatcher._trigger_ready_steps.assert_not_awaited()
        [failure, failed_topic] = dispatcher.publish_event.await_args.args
        assert isinstance(failure, ExceptionEvent)
        assert "_ScopedAgent/finance-bot" in failure.message
        assert failed_topic.run_id == topic.run_id

    @pytest.mark.asyncio
    async def test_the_refusal_still_answers_the_delegating_run(self, dispatcher) -> None:
        """The delegation is stored before the refusal, so the teardown of the failed run reaches the caller."""
        topic = _topic(agent_id="finance-bot")

        await _handle(dispatcher, _delegated_start(_user(HR_BOT_SCOPE)), topic)

        assert await RunContext.for_topic(dispatcher.redis, topic).get(AgentDispatcher._DELEGATED_BY_KEY)

    @pytest.mark.asyncio
    async def test_an_agent_inside_the_scope_runs(self, dispatcher) -> None:
        await _handle(dispatcher, _delegated_start(_user(HR_BOT_SCOPE)), _topic(agent_id="hr-bot"))

        dispatcher._config_client.fetch_config.assert_awaited_once()
        dispatcher.publish_event.assert_not_awaited()
        dispatcher._trigger_ready_steps.assert_awaited_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("user", [_user(None), None])
    async def test_a_delegation_without_a_scope_runs_as_before(self, dispatcher, user: UserIdentity | None) -> None:
        await _handle(dispatcher, _delegated_start(user), _topic(agent_id="finance-bot"))

        dispatcher._config_client.fetch_config.assert_awaited_once()
        dispatcher.publish_event.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_start_nobody_delegated_is_left_to_the_api(self, dispatcher) -> None:
        """The API checks the starts a token makes itself; the memory writer is reached without a delegation."""
        await _handle(dispatcher, StartEvent(user=_user(HR_BOT_SCOPE)), _topic(agent_id="finance-bot"))

        dispatcher._config_client.fetch_config.assert_awaited_once()
        dispatcher.publish_event.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_the_scope_reaches_the_run_s_steps(self, dispatcher) -> None:
        topic = _topic(agent_id="hr-bot")

        await _handle(dispatcher, _delegated_start(_user(HR_BOT_SCOPE)), topic)

        stored_user = await RunContext.for_topic(dispatcher.redis, topic).get("user")
        assert UserIdentity.model_validate(stored_user).token_scope == HR_BOT_SCOPE


class TestTheScopeHoldsAcrossTwoDelegations:
    """A scoped run delegates to B, and B to C. B's user is the one A's dispatcher stamped, so C sees A's scope."""

    @pytest.mark.asyncio
    async def test_c_receives_the_original_scope_over_the_wire(self, dispatcher) -> None:
        second_start = await _delegate_twice(dispatcher, "finance-bot")

        assert second_start.user.id == "alice"
        assert second_start.user.token_scope == HR_BOT_SCOPE
        assert second_start.delegated_by.depth == 2

    @pytest.mark.asyncio
    async def test_c_outside_the_original_scope_is_refused(self, dispatcher) -> None:
        second_start = await _delegate_twice(dispatcher, "finance-bot")
        dispatcher._config_client.fetch_config.reset_mock()

        await _handle(dispatcher, second_start, _topic(agent_id="finance-bot", run_id="finance-run"))

        dispatcher._config_client.fetch_config.assert_not_awaited()
        [failure, _] = dispatcher.publish_event.await_args.args
        assert isinstance(failure, ExceptionEvent)
        assert "_ScopedAgent/finance-bot" in failure.message

    @pytest.mark.asyncio
    async def test_c_inside_the_original_scope_runs(self, dispatcher) -> None:
        second_start = await _delegate_twice(dispatcher, "hr-bot")
        dispatcher._config_client.fetch_config.reset_mock()

        await _handle(dispatcher, second_start, _topic(agent_id="hr-bot", run_id="second-hr-run"))

        dispatcher._config_client.fetch_config.assert_awaited_once()
        dispatcher.publish_event.assert_not_awaited()
