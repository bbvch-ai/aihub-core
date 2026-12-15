import time

from swiss_ai_hub.core.events.agent import ToolApprovalRequestEvent

from swiss_ai_hub.agent.context.run.run_context import RunContext


class PendingToolApprovals:
    """The approval requests a run is waiting on, kept in the run's context by request id.

    The answer a chat client sends back carries its own copy of the request, which the client is free to change.
    Only the stored request decides what runs, and taking it removes it, so one request is answered at most once.

    A run asks one approval at a time. Chat clients end their stream at the first request they see and only learn of
    later events, so a second request published next to it would never reach the user and the run would wait on it
    forever. The other requests wait in the run's context, oldest first, until the one being asked is answered.
    """

    _ASKING_KEY = "tool_loop:asking_approval"
    _WAITING_PREFIX = "tool_loop:waiting_approval:"
    _CLAIMING = ""

    @staticmethod
    async def keep(request: ToolApprovalRequestEvent, run_context: RunContext) -> None:
        await run_context.set(PendingToolApprovals._key(request.event_id), request.model_dump(mode="json"))

    @staticmethod
    async def take(request_id: str, run_context: RunContext) -> ToolApprovalRequestEvent | None:
        stored = await run_context.pop(PendingToolApprovals._key(request_id))
        return ToolApprovalRequestEvent.model_validate(stored) if stored else None

    @staticmethod
    async def queue(request: ToolApprovalRequestEvent, run_context: RunContext) -> None:
        """Keeps the request and lines it up behind the ones already waiting to be asked."""
        await PendingToolApprovals.keep(request, run_context)
        await run_context.set(PendingToolApprovals._WAITING_PREFIX + request.event_id, time.time_ns())

    @staticmethod
    async def release(request_id: str, run_context: RunContext) -> None:
        """Frees the run to ask its next approval once `request_id`, the one being asked, is answered."""
        if await run_context.get(PendingToolApprovals._ASKING_KEY) == request_id:
            await run_context.delete(PendingToolApprovals._ASKING_KEY)

    @staticmethod
    async def next_to_ask(run_context: RunContext) -> ToolApprovalRequestEvent | None:
        """The oldest waiting request, now the one being asked; None while another is asked or none waits.

        Whoever frees the turn last looks once more, so a request lined up while the turn was being freed is never
        left waiting with nobody asking it."""
        while await run_context.set_if_absent(PendingToolApprovals._ASKING_KEY, PendingToolApprovals._CLAIMING):
            request = await PendingToolApprovals._take_oldest_waiting(run_context)
            if request is not None:
                await run_context.set(PendingToolApprovals._ASKING_KEY, request.event_id)
                return request
            await run_context.delete(PendingToolApprovals._ASKING_KEY)
            if not await PendingToolApprovals._waiting(run_context):
                return None
        return None

    @staticmethod
    async def _take_oldest_waiting(run_context: RunContext) -> ToolApprovalRequestEvent | None:
        """Removes the oldest waiting request from the line; one no longer kept, answered meanwhile, is skipped."""
        for request_id in await PendingToolApprovals._waiting(run_context):
            if await run_context.pop(PendingToolApprovals._WAITING_PREFIX + request_id) is None:
                continue
            stored = await run_context.get(PendingToolApprovals._key(request_id))
            if stored is not None:
                return ToolApprovalRequestEvent.model_validate(stored)
        return None

    @staticmethod
    async def _waiting(run_context: RunContext) -> list[str]:
        """The ids of the waiting requests, oldest first."""
        waiting = {
            key.removeprefix(PendingToolApprovals._WAITING_PREFIX): queued_at
            for key, queued_at in (await run_context.get_all()).items()
            if key.startswith(PendingToolApprovals._WAITING_PREFIX)
        }
        return sorted(waiting, key=lambda request_id: (waiting[request_id], request_id))

    @staticmethod
    def _key(request_id: str) -> str:
        return f"tool_loop:pending_approval:{request_id}"
