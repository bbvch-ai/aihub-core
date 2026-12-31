import asyncio
import logging
from collections.abc import Callable, Coroutine

from cachetools import TTLCache
from swiss_ai_hub.core.events.agent import DisplayEvent
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.persistence.messaging.entities.thread_entity import ThreadEntity
from swiss_ai_hub.core.topics.agents import AgentInstanceTopic

from swiss_ai_hub.api.persistance.events.event_persister import EventPersister
from swiss_ai_hub.api.sockets.manager.web_socket_manager import WebSocketManager

logger = logging.getLogger(__name__)

_THREAD_CACHE: TTLCache[str, asyncio.Task[ThreadEntity]] = TTLCache(maxsize=128, ttl=60)
# Each cached list is extended in place as agents speak (thread_agents, _add_speaker). A copy would let an agent that
# starts speaking after the lookup past scoped connections until the entry expires.
_SPEAKER_CACHE: TTLCache[str, asyncio.Task[list[tuple[str, str]]]] = TTLCache(maxsize=128, ttl=60)


class WebSocketSender:
    """
    Responsible for sending relevant DisplayEvents to all users
    associated with a given thread via their active WebSocket connections.

    When an event occurs (e.g., chunks of data from an agent), the front-end connected via WebSockets
    needs to be updated in real time. This class:
    - Looks up the thread to find its associated users.
    - Constructs a ContextualizedAgentEvent from the DisplayEvent.
    - Sends the ContextualizedAgentEvent to each user's WebSocket connection(s).

    This abstraction keeps the pipeline clean: the event handler receives a DisplayEvent, and
    WebSocketSender ensures it reaches every relevant user interface.

    Suppose a user interface is displaying messages from a conversation thread. When new text chunks
    or display events arrive, `WebSocketSender` ensures all connected clients in that thread see them
    immediately.
    """

    def __init__(self, ws_manager: WebSocketManager, event_persister: EventPersister):
        self.ws_manager = ws_manager
        self.event_persister = event_persister

    @staticmethod
    async def get_thread(thread_id: str) -> ThreadEntity:
        """Retrieves the thread an event belongs to, for its users and agents."""
        return await WebSocketSender._shared_lookup(_THREAD_CACHE, thread_id, ThreadEntity.get_thread_by_id)

    async def thread_agents(self, thread: ThreadEntity, topic: AgentInstanceTopic) -> list[tuple[str, str]]:
        """Every agent stored on the thread or with an event in it, which a scoped connection must cover as a thread
        read must. The event's own agent joins the cached speakers, so an agent that starts speaking after the lookup
        holds back the thread's later events too, not only its own."""
        speakers = await WebSocketSender._shared_lookup(_SPEAKER_CACHE, topic.thread_id, self._speakers_of)
        for agent in WebSocketManager.agents_of_event(topic):
            if agent not in speakers:
                speakers.append(agent)
        return [(agent.agent_class, agent.agent_id) for agent in thread.agents] + speakers

    @staticmethod
    def note_speaker(topic: AgentInstanceTopic) -> None:
        """Adds the event's agent to the thread's cached speakers without a lookup, so a scoped connection opening
        within the cache's minute does not miss an agent that spoke while none was open."""
        lookup = _SPEAKER_CACHE.get(topic.thread_id)
        if lookup is None:
            return
        for agent in WebSocketManager.agents_of_event(topic):
            if lookup.done():
                WebSocketSender._add_speaker(lookup, agent)
            else:
                lookup.add_done_callback(lambda done, agent=agent: WebSocketSender._add_speaker(done, agent))

    @staticmethod
    def _add_speaker(lookup: asyncio.Task[list[tuple[str, str]]], agent: tuple[str, str]) -> None:
        if lookup.cancelled() or lookup.exception() is not None:
            return
        if agent not in lookup.result():
            lookup.result().append(agent)

    async def _speakers_of(self, thread_id: str) -> list[tuple[str, str]]:
        """Waits for the events received so far, because the result is cached and must not miss an agent that spoke. The
        wait is part of the shared lookup, so all events of the thread wait for the same thing and stay in order. It has
        no time limit: giving up would send a scoped token events of a thread it may not read."""
        await self.event_persister.wait_until_stored()
        speakers = await asyncio.to_thread(PersistedAgentEventEntity.agents_by_thread, [thread_id])
        return speakers.get(thread_id, [])

    @staticmethod
    async def _shared_lookup[T](
        cache: TTLCache[str, asyncio.Task[T]], thread_id: str, load: Callable[[str], Coroutine[object, object, T]]
    ) -> T:
        """Caches the lookup task rather than its result: each display event is handled in its own task, and caching
        only the result let every event of a burst miss the cache while the first lookup was still waiting.
        """
        lookup = cache.get(thread_id)
        if lookup is None:
            lookup = asyncio.create_task(load(thread_id))
            lookup.add_done_callback(lambda done: WebSocketSender._forget_failed_lookup(cache, thread_id, done))
            cache[thread_id] = lookup
        # Shielded: one cancelled event handler must not cancel the lookup that the other events are waiting for.
        return await asyncio.shield(lookup)

    @staticmethod
    def _forget_failed_lookup[T](cache: TTLCache[str, asyncio.Task[T]], thread_id: str, done: asyncio.Task[T]) -> None:
        """Drops a cancelled or failed lookup, so a later event retries it instead of inheriting the failure."""
        if (done.cancelled() or done.exception() is not None) and cache.get(thread_id) is done:
            del cache[thread_id]

    async def send_event(self, event: DisplayEvent, topic: AgentInstanceTopic):
        """
        Given a DisplayEvent and its topic context:
        - Find the thread's users.
        - Convert the event into a ContextualizedAgentEvent.
        - Send the event to each user via WebSocketManager.

        Only a member's scoped connection needs the thread's agents, so they are looked up only when one is open, and
        after the other connections got the event: the lookup waits for the events received so far to be stored.
        """
        logger.debug(f"Sending event {event.event_name} to thread {topic.thread_id}")
        thread = await self.get_thread(topic.thread_id)
        user_ids = [user.user_id for user in thread.users]
        # Before anything is sent, so a later event of the thread that overtakes this one knows its agent.
        self.note_speaker(topic)
        for user_id in user_ids:
            await self.ws_manager.send_agent_event(event, topic, user_id)
        if not self.ws_manager.has_scoped_connection(user_ids):
            return
        thread_agents = await self.thread_agents(thread, topic)
        for user_id in user_ids:
            await self.ws_manager.send_agent_event_to_scoped(event, topic, user_id, thread_agents)
