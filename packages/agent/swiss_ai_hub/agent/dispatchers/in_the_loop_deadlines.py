import json
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Annotated, cast

from nats.js import JetStreamContext
from swiss_ai_hub.core.events import BaseEvent
from swiss_ai_hub.core.events.agent import (
    AgentDelegation,
    AgentDelegationDeadline,
    AgentInTheLoopExceptionEvent,
    AgentInTheLoopRequestEvent,
    AgentInTheLoopResponseEvent,
    BotInTheLoopRequestEvent,
    BotInTheLoopResponseEvent,
    HumanInTheLoopRequestEvent,
    HumanInTheLoopResponseEvent,
    InTheLoopTimeoutEvent,
)
from swiss_ai_hub.core.topic_managers import AgentClassTopicManager, AgentThreadTopicManager
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.context.run.run_context import RunContext

logger = logging.getLogger(__name__)

type InTheLoopRequest = HumanInTheLoopRequestEvent | AgentInTheLoopRequestEvent | BotInTheLoopRequestEvent


class InTheLoopDeadlines:
    """
    Deadlines of the questions a run asks humans, agents and bots, kept by NATS rather than by a process.

    A request with `timeout_seconds` gets its timeout event published ahead of time as a scheduled message, which
    JetStream delivers onto the run's own control subject at the deadline, so the fallback fires even when every
    dispatcher restarted in between. The first of answer and timeout settles the request; the other is dropped.
    """

    _EXTENSION_INTERVAL_SECONDS = 10.0
    """Progress may come with every streamed token; pushing a deadline back this often is enough."""

    _DEADLINE_KEY = "_in_the_loop_deadline:{request_event_id}"
    _SETTLED_KEY = "_in_the_loop_settled:{request_event_id}"
    _CALLEE_KEY = "_in_the_loop_callee:{request_event_id}"

    def __init__(self, js: JetStreamContext, topic_manager: AgentClassTopicManager):
        self.js = js
        self.topic_manager = topic_manager
        self._extended_at: dict[str, float] = {}

    async def arm(
        self,
        request: Annotated[InTheLoopRequest, "A request whose `timeout_seconds` is set."],
        thread_topic_manager: Annotated[AgentThreadTopicManager, "The asking run's topics."],
        run_context: RunContext,
    ) -> Annotated[AgentDelegationDeadline | None, "What the asked agent needs to push the deadline back, if it may."]:
        """Schedules the request's timeout. Called before the request is published, so no answer can precede it."""
        if request.timeout_seconds is None:
            return None
        timeout = request.timed_out()
        armed_at = datetime.now(UTC)
        deadline_subject = self.topic_manager.get_subject_for_in_the_loop_deadline(request.event_id)
        target = thread_topic_manager.get_subject_for_control_event_in_thread(timeout.event_name, timeout.event_id)
        await run_context.set(self._DEADLINE_KEY.format(request_event_id=request.event_id), deadline_subject)
        if request.is_aitl_request_event:
            callee = cast(AgentInTheLoopRequestEvent, request).other_agent_topic
            await run_context.set(
                self._CALLEE_KEY.format(request_event_id=request.event_id), callee.model_dump(mode="json")
            )
        payload = timeout.model_dump_json(serialize_as_any=True)
        await self._schedule(deadline_subject, target, payload, armed_at + timedelta(seconds=request.timeout_seconds))
        if not request.is_aitl_request_event:
            return None
        max_timeout_seconds = cast(AgentInTheLoopRequestEvent, request).max_timeout_seconds
        if max_timeout_seconds is None:
            return None
        return AgentDelegationDeadline(
            subject=deadline_subject,
            target_subject=target,
            timeout_event=json.loads(payload),
            timeout_seconds=request.timeout_seconds,
            max_timeout_seconds=max_timeout_seconds,
            latest_at=armed_at + timedelta(seconds=max_timeout_seconds),
        )

    async def extend(
        self,
        delegation: Annotated[AgentDelegation, "Who waits for the run that just made progress."],
    ) -> None:
        """
        Starts the caller's wait anew, up to its maximum. A message on the schedule's subject replaces the pending one.

        Progress reported just as the request is settled may arm its timeout again; `settles` drops it. A deadline that
        cannot be pushed back must not fail the work whose progress it reports, so that is only logged.
        """
        deadline = delegation.deadline
        if deadline is None or not self._is_due(delegation.request_event_id, deadline.timeout_seconds):
            return
        now = datetime.now(UTC)
        if now >= deadline.latest_at:
            return
        moment = min(now + timedelta(seconds=deadline.timeout_seconds), deadline.latest_at)
        maximum = deadline.max_timeout_seconds if moment == deadline.latest_at else None
        timeout_event = {**deadline.timeout_event, "max_timeout_seconds": maximum}
        try:
            await self._schedule(deadline.subject, deadline.target_subject, json.dumps(timeout_event), moment)
        except Exception:
            logger.warning("Could not push back the deadline of %s", delegation.request_event_id, exc_info=True)

    def _is_due(self, request_event_id: str, timeout_seconds: float) -> bool:
        now = time.monotonic()
        self._extended_at = {
            request: at for request, at in self._extended_at.items() if now - at < self._EXTENSION_INTERVAL_SECONDS
        }
        last = self._extended_at.get(request_event_id)
        if last is not None and now - last < timeout_seconds / 4:
            return False
        self._extended_at[request_event_id] = now
        return True

    async def _schedule(self, subject: str, target_subject: str, payload: str, moment: datetime) -> None:
        deadline = InTheLoopDeadlines._whole_second_after(moment)
        await self.js.publish(
            subject,
            payload.encode(),
            headers={
                "Nats-Schedule": f"@at {deadline.strftime('%Y-%m-%dT%H:%M:%SZ')}",
                "Nats-Schedule-Target": target_subject,
            },
        )

    async def settles(
        self,
        event: Annotated[BaseEvent, "An incoming control event."],
        run_context: RunContext,
    ) -> Annotated[bool, "False for the answer or timeout of a request that is settled already."]:
        """
        Lets the first answer or timeout of a request with a deadline through, and only that one.

        A request without a deadline is never tracked here, so its answers pass as they always did. A timeout that
        fires after the answer, or a backup restore replaying an overdue one, finds the request settled and is
        dropped. The winner is recorded by its event id, so its own redelivery passes again instead of being taken for
        the loser. Nothing is purged here: see `cancel_answered`.
        """
        request_event_id = self.request_answered_by(event)
        if request_event_id is None:
            return True
        if await run_context.get(self._DEADLINE_KEY.format(request_event_id=request_event_id)) is None:
            return True
        settled_key = self._SETTLED_KEY.format(request_event_id=request_event_id)
        if not await run_context.set_if_absent(settled_key, event.event_id):
            if await run_context.get(settled_key) == event.event_id:
                return True
            logger.info(f"Dropped {event.event_name}: request {request_event_id} was settled already")
            return False
        return True

    async def callee_of(
        self,
        timeout: Annotated[InTheLoopTimeoutEvent, "A timeout that settled its request."],
        run_context: RunContext,
    ) -> Annotated[AgentInstanceTopic | None, "The run an agent request timed out on; None for a human or bot one."]:
        callee = await run_context.get(self._CALLEE_KEY.format(request_event_id=timeout.request_event_id))
        return AgentInstanceTopic.model_validate(callee) if callee else None

    async def cancel_answered(
        self,
        event: Annotated[BaseEvent, "A control event that settled its request and has been handled."],
        run_context: RunContext,
    ) -> None:
        """
        Purges the pending timeout of a request its answer settled, once the answer is stored and its steps triggered.

        Only an optimisation, since a timeout firing after the answer is dropped anyway, so it runs last. Run before
        the answer was handled, a purge that failed would end the handling: the subscriber acks before it handles, so
        the answer would never be redelivered, and the timeout, dropped as the loser, could not stand in for it.
        """
        if event.is_in_the_loop_timeout_event:
            return
        request_event_id = self.request_answered_by(event)
        if request_event_id is None:
            return
        deadline_subject = await run_context.get(self._DEADLINE_KEY.format(request_event_id=request_event_id))
        if deadline_subject is not None:
            await self.js.purge_stream(self.topic_manager.get_stream()[0], subject=deadline_subject)

    async def cancel_open(self, run_context: RunContext) -> None:
        """
        Purges the deadlines a run leaves behind when it ends: a fired timeout would only be dropped, but it would sit
        in the stream until then. Settled ones too, since an answer whose steps ended the run may not have reached
        `cancel_answered` before the run context was gone; purging one already purged is a no-op.
        """
        deadline_prefix = self._DEADLINE_KEY.split("{")[0]
        for key, deadline_subject in (await run_context.get_all()).items():
            if key.startswith(deadline_prefix):
                await self.js.purge_stream(self.topic_manager.get_stream()[0], subject=deadline_subject)

    @staticmethod
    def _whole_second_after(moment: datetime) -> datetime:
        """The schedule takes whole seconds; rounding down would let a deadline fire up to a second early."""
        whole = moment.replace(microsecond=0)
        return whole if whole == moment else whole + timedelta(seconds=1)

    @staticmethod
    def request_answered_by(event: BaseEvent) -> str | None:
        """The `event_id` of the in-the-loop request an event answers or times out, None for any other event."""
        if event.is_in_the_loop_timeout_event:
            return cast(InTheLoopTimeoutEvent, event).request_event_id
        if event.is_aitl_response_event or event.is_aitl_exception_event:
            return cast(AgentInTheLoopResponseEvent | AgentInTheLoopExceptionEvent, event).request_event_id
        if event.is_hitl_response_event or event.is_bitl_response_event:
            return cast(HumanInTheLoopResponseEvent | BotInTheLoopResponseEvent, event).request_event.event_id
        return None
