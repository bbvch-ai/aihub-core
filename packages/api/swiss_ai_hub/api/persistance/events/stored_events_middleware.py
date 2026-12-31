from starlette.types import ASGIApp, Receive, Scope, Send


class StoredEventsMiddleware:
    """Holds a request back until the events the API received before it are stored.

    A client sees an event the moment it arrives, while `EventPersister` stores it a little later, seconds later in a
    burst. Without the wait, an answer to a question the agent just asked would not find the question and would start a
    new run instead. The exempt routes are the health probes: a slow database must not make them fail.
    """

    def __init__(self, app: ASGIApp, exempt_routes: tuple[str, ...] = ()) -> None:
        self.app = app
        self.exempt_routes = exempt_routes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket") and not self._exempt(scope):
            persister = getattr(scope["app"].state, "event_persister", None)
            if persister is not None:
                await persister.wait_until_stored()
        await self.app(scope, receive, send)

    def _exempt(self, scope: Scope) -> bool:
        path = scope["path"].removeprefix(scope.get("root_path", ""))
        return any(path == route or path.startswith(f"{route}/") for route in self.exempt_routes)
