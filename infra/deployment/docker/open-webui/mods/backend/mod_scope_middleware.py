from aihub_mods.callable_registry import CallableRegistry
from starlette.requests import Request
from starlette.types import ASGIApp, Receive, Scope, Send


class ModScopeMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        management = path.startswith("/_aihub/mods/") and not path.startswith("/_aihub/mods/tenants/")
        host = getattr(scope["app"].state, "aihub_mods", None)
        runtime = host.global_runtime if host is not None else None
        if management:
            global_handlers = {}
        elif runtime:
            global_handlers = runtime.handlers(Request(scope))
        else:
            global_handlers = dict(CallableRegistry.global_handlers)
        scope.setdefault("state", {})["aihub_global_handlers"] = global_handlers
        token = CallableRegistry.active.set(global_handlers)
        try:
            await self.app(scope, receive, send)
        finally:
            CallableRegistry.active.reset(token)
