from collections.abc import Awaitable, Callable

from fastapi import HTTPException
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.persistence.messaging.entities.thread_entity import ThreadEntity
from swiss_ai_hub.core.routes import ChatService

from swiss_ai_hub.api.routes.thread.dto.thread_dto import ThreadDTO


class ThreadAccess:
    """Who may read a thread and who may post into it, decided in one place for every thread and event endpoint.

    Membership alone is not enough for a scoped API token: it reaches only the threads whose agents all lie within its
    scope, those stored on the thread and those with an event in it, because reading or writing a thread touches
    every agent in it.
    """

    NO_THREAD_ACCESS_DETAIL = "You do not have access to this thread. Please contact the process owner."

    @staticmethod
    def is_member(thread: ThreadDTO, user: UserIdentity) -> bool:
        return user.id in [thread_user.id for thread_user in thread.users]

    @staticmethod
    async def thread_in_token_scope(thread: ThreadDTO, user: UserIdentity) -> bool:
        """Whether the user's API token, if scoped, reaches every agent of the thread."""
        return await ThreadEntity.within_token_scope(thread.id, thread.stored_agents, user.token_scope)

    @staticmethod
    async def can_view(thread: ThreadDTO, user: UserIdentity) -> bool:
        """Members and sysadmins may read any thread; a process grants access only to the threads it generated."""
        member_ids = [thread_user.id for thread_user in thread.users]
        return await ThreadAccess._may_view(
            member_ids,
            lambda: ThreadAccess.thread_in_token_scope(thread, user),
            thread.process_class,
            thread.process_id,
            user,
        )

    @staticmethod
    async def can_view_entity(thread: ThreadEntity, user: UserIdentity) -> bool:
        """The same rule on the stored thread, for a hot path that cannot afford building the full thread DTO."""
        member_ids = [thread_user.user_id for thread_user in thread.users]
        stored_agents = [(agent.agent_class, agent.agent_id) for agent in thread.agents]
        return await ThreadAccess._may_view(
            member_ids,
            lambda: ThreadEntity.within_token_scope(str(thread.id), stored_agents, user.token_scope),
            thread.process_class,
            thread.process_id,
            user,
        )

    @staticmethod
    async def _may_view(
        member_ids: list[str],
        in_token_scope: Callable[[], Awaitable[bool]],
        process_class: str | None,
        process_id: str | None,
        user: UserIdentity,
    ) -> bool:
        """``in_token_scope`` is called only for a member, so a scoped outsider costs no event lookup."""
        if user.is_sys_admin or (user.id in member_ids and await in_token_scope()):
            return True
        if process_class is None or process_id is None:
            return False
        return AccessChecker.from_user(user).has_access_to_process(process_class, process_id)

    @staticmethod
    async def ensure_can_view(thread: ThreadDTO, user: UserIdentity) -> None:
        if not await ThreadAccess.can_view(thread, user):
            raise HTTPException(status_code=403, detail=ThreadAccess.NO_THREAD_ACCESS_DETAIL)

    @staticmethod
    async def ensure_can_post(thread: ThreadDTO, user: UserIdentity) -> None:
        """Only members post: the event distributor refuses anyone else, so reject them before anything is sent."""
        if not ThreadAccess.is_member(thread, user):
            raise HTTPException(status_code=403, detail=ThreadAccess.NO_THREAD_ACCESS_DETAIL)
        await ThreadAccess.ensure_thread_in_token_scope(thread, user)

    @staticmethod
    async def ensure_thread_in_token_scope(thread: ThreadDTO, user: UserIdentity) -> None:
        """Refuses a scoped token any change to a thread it could not read."""
        if not await ThreadAccess.thread_in_token_scope(thread, user):
            raise HTTPException(status_code=403, detail=ChatService.OUTSIDE_TOKEN_SCOPE_DETAIL)

    @staticmethod
    def ensure_agents_in_token_scope(agents: list[tuple[str, str]], user: UserIdentity) -> None:
        """Refuses a scoped token to bring an agent outside its scope into a thread."""
        if not AccessChecker.scope_permits_agents(user.token_scope, agents):
            raise HTTPException(status_code=403, detail=ChatService.OUTSIDE_TOKEN_SCOPE_DETAIL)
