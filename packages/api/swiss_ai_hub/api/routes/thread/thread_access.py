from fastapi import HTTPException
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.persistence.messaging.entities.thread_entity import ThreadEntity

from swiss_ai_hub.api.routes.thread.dto.thread_dto import ThreadDTO


class ThreadAccess:
    """Who may read a thread and who may post into it, decided in one place for every thread and event endpoint.

    Membership alone is not enough for a scoped API token: it reaches only the threads whose agents all lie within its
    scope, because reading or writing a thread touches every agent in it.
    """

    NO_THREAD_ACCESS_DETAIL = "You do not have access to this thread. Please contact the process owner."
    OUTSIDE_TOKEN_SCOPE_DETAIL = "This API token is not scoped to every agent in this thread."

    @staticmethod
    def is_member(thread: ThreadDTO, user: UserIdentity) -> bool:
        return user.id in [thread_user.id for thread_user in thread.users]

    @staticmethod
    def in_token_scope(agents: list[tuple[str, str]], user: UserIdentity) -> bool:
        """Whether the user's API token, if scoped, reaches every ``(agent_class, agent_id)`` of a thread."""
        return AccessChecker.scope_permits_agents(user.token_scope, agents)

    @staticmethod
    def thread_agents(thread: ThreadDTO) -> list[tuple[str, str]]:
        return thread.stored_agents

    @staticmethod
    def can_view(thread: ThreadDTO, user: UserIdentity) -> bool:
        """Members and sysadmins may read any thread; a process grants access only to the threads it generated."""
        member_ids = [thread_user.id for thread_user in thread.users]
        agents = ThreadAccess.thread_agents(thread)
        return ThreadAccess._may_view(member_ids, agents, thread.process_class, thread.process_id, user)

    @staticmethod
    def can_view_entity(thread: ThreadEntity, user: UserIdentity) -> bool:
        """The same rule on the stored thread, for a hot path that cannot afford building the full thread DTO."""
        member_ids = [thread_user.user_id for thread_user in thread.users]
        agents = [(agent.agent_class, agent.agent_id) for agent in thread.agents]
        return ThreadAccess._may_view(member_ids, agents, thread.process_class, thread.process_id, user)

    @staticmethod
    def _may_view(
        member_ids: list[str],
        agents: list[tuple[str, str]],
        process_class: str | None,
        process_id: str | None,
        user: UserIdentity,
    ) -> bool:
        if user.is_sys_admin or (user.id in member_ids and ThreadAccess.in_token_scope(agents, user)):
            return True
        if process_class is None or process_id is None:
            return False
        return AccessChecker.from_user(user).has_access_to_process(process_class, process_id)

    @staticmethod
    def ensure_can_view(thread: ThreadDTO, user: UserIdentity) -> None:
        if not ThreadAccess.can_view(thread, user):
            raise HTTPException(status_code=403, detail=ThreadAccess.NO_THREAD_ACCESS_DETAIL)

    @staticmethod
    def ensure_can_post(thread: ThreadDTO, user: UserIdentity) -> None:
        """Only members post: the event distributor refuses anyone else, so reject them before anything is sent."""
        if not ThreadAccess.is_member(thread, user):
            raise HTTPException(status_code=403, detail=ThreadAccess.NO_THREAD_ACCESS_DETAIL)
        ThreadAccess.ensure_in_token_scope(ThreadAccess.thread_agents(thread), user)

    @staticmethod
    def ensure_in_token_scope(agents: list[tuple[str, str]], user: UserIdentity) -> None:
        """Refuses a scoped token a change that involves an agent outside its scope, such as adding one to a thread."""
        if not ThreadAccess.in_token_scope(agents, user):
            raise HTTPException(status_code=403, detail=ThreadAccess.OUTSIDE_TOKEN_SCOPE_DETAIL)
