from fastapi import HTTPException, params, status
from fastapi.routing import APIRoute
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class BodySizeLimitMiddleware:
    """Rejects a request body past the limit while it arrives, before anything reads it whole.

    FastAPI reads the full body of every endpoint that takes one, whatever its content type, so the bound applies to all
    bodies: limiting only JSON would let a caller pass any other type, or none, and still be buffered. The API runs a
    single worker, so one oversized body would stall or exhaust it for every other caller. A form upload to a route that
    parses a form skips it, since Starlette spools the form's files to disk; the caller's `multipart/form-data` label
    alone does not, because a route that takes no form reads the body whole whatever it is labelled. A form upload to a
    path in `form_upload_limits` is bounded by that path's file limit instead, so an oversized file is refused from its
    declared length before the form is read; the endpoint still checks the file itself. The exempt paths stream and
    bound their bodies themselves.
    """

    # A form wraps the file in a boundary and part headers, so the body of a file at its limit is slightly over it.
    MULTIPART_OVERHEAD_BYTES = 64 * 1024
    FILE_TOO_LARGE_DETAIL = "The file is too large."

    def __init__(
        self,
        app: ASGIApp,
        max_bytes: int,
        exempt_path_suffixes: tuple[str, ...] = (),
        form_upload_limits: dict[str, int] | None = None,
    ) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.exempt_path_suffixes = exempt_path_suffixes
        self.form_upload_limits = form_upload_limits or {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].endswith(self.exempt_path_suffixes):
            await self.app(scope, receive, send)
            return
        content_length = Headers(scope=scope).get("content-length", "")
        declared = int(content_length) if content_length.isdigit() else None
        await self.app(scope, self._bounded(scope, receive, declared), send)

    def _bounded(self, scope: Scope, receive: Receive, declared: int | None) -> Receive:
        """Counts what the body actually delivers, which a chunked body does not announce.

        Which bound applies is decided on the first read: an endpoint reads its body only after routing has put the
        matched route into the scope, while the middleware runs before any route is known. A body that announces a
        length past its bound is refused at that first read, before a byte of it is received; raising rather than
        answering here lets the app's exception handlers word the 413 as the route's clients expect.
        """
        received = 0

        async def bounded_receive() -> Message:
            nonlocal received
            limit, detail = self._limit(scope)
            if limit is not None and declared is not None and declared > limit:
                raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail)
            message = await receive()
            if message["type"] == "http.request" and limit is not None:
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail)
            return message

        return bounded_receive

    def _limit(self, scope: Scope) -> tuple[int | None, str]:
        if not self._is_form_upload(scope):
            return self.max_bytes, f"The request body is larger than the {self.max_bytes} bytes a request may have."
        for path_suffix, file_limit in self.form_upload_limits.items():
            if scope["path"].endswith(path_suffix):
                return file_limit + self.MULTIPART_OVERHEAD_BYTES, self.FILE_TOO_LARGE_DETAIL
        return None, ""

    def _is_form_upload(self, scope: Scope) -> bool:
        route = scope.get("route")
        return (
            self._labelled_multipart(scope)
            and isinstance(route, APIRoute)
            and route.body_field is not None
            and isinstance(route.body_field.field_info, params.Form)
        )

    @staticmethod
    def _labelled_multipart(scope: Scope) -> bool:
        return Headers(scope=scope).get("content-type", "").split(";")[0].strip().lower() == "multipart/form-data"
