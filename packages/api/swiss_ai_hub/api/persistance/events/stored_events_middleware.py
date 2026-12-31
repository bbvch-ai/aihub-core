import asyncio
import logging
from typing import ClassVar

from starlette.types import ASGIApp, Receive, Scope, Send

from swiss_ai_hub.api.persistance.events.event_persister import EventPersister

logger = logging.getLogger(__name__)


class StoredEventsMiddleware:
    """Holds a request back until the events the API received before it are stored.

    A client sees an event the moment it arrives, while `EventPersister` stores it a little later, seconds later in a
    burst. Without the wait, an answer to a question the agent just asked would not find the question and would start a
    new run instead. The exempt routes are the health probes: a slow database must not make them fail. The wait
    ends after `MAX_WAIT_SECONDS`, because a database that stores nothing would otherwise hang every request.
    """

    MAX_WAIT_SECONDS: ClassVar[float] = 15.0

    def __init__(self, app: ASGIApp, exempt_routes: tuple[str, ...] = ()) -> None:
        self.app = app
        self.exempt_routes = exempt_routes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket") and not self._exempt(scope):
            persister = getattr(scope["app"].state, "event_persister", None)
            if persister is not None:
                await self._wait(persister)
        await self.app(scope, receive, send)

    async def _wait(self, persister: EventPersister) -> None:
        try:
            await asyncio.wait_for(persister.wait_until_stored(), timeout=self.MAX_WAIT_SECONDS)
        except TimeoutError:
            logger.warning("Serving a request before the earlier events are stored; it may miss the latest events")

    def _exempt(self, scope: Scope) -> bool:
        path = scope["path"].removeprefix(scope.get("root_path", ""))
        return any(path == route or path.startswith(f"{route}/") for route in self.exempt_routes)
