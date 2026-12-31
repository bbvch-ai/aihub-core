import asyncio
import hashlib
import hmac
import re
from datetime import datetime
from typing import Any, Self

from beanie import Document
from beanie.exceptions import DocumentNotFound
from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field
from pymongo import ASCENDING, DESCENDING, IndexModel

from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.persistence.messaging.entities.types.thread_filters import ThreadFilters
from swiss_ai_hub.core.persistence.messaging.entities.types.thread_sort import SortOrder
from swiss_ai_hub.core.secrets.secret_encryption_service import SecretEncryptionService

_SCHEDULED_THREAD_KEY_DOMAIN = b"swiss-ai-hub:scheduled-thread-id:"
# Its own domain, so no profile id string ("schedule/<id>" as class/id) can ever map to a schedule's thread.
_SCHEDULE_THREAD_KEY_DOMAIN = b"swiss-ai-hub:schedule-thread-id:"
_USER_ID_PATH = "users.user_id"
_AGENT_ID_PATH = "agents.agent_id"
_AGENT_CLASS_PATH = "agents.agent_class"


class User(BaseModel):
    model_config = ConfigDict(extra="allow")

    user_id: str


class AgentInstanceRef(BaseModel):
    """Reference to an agent instance participating in a thread."""

    model_config = ConfigDict(extra="allow")

    agent_id: str
    agent_class: str


class ThreadEntity(Document):
    """A conversation: the users and agent instances in it, and the process walkthrough it belongs to, if any.

    Unknown fields are kept (`extra="allow"`): the MongoEngine document ran `strict: False`, so stored rows may
    carry fields this model does not declare, and a full rewrite must not drop them. `created_at` stays naive
    local time, as MongoEngine wrote it (see #1971).
    """

    model_config = ConfigDict(extra="allow")

    name: str
    created_at: datetime
    process_class: str | None = None
    process_id: str | None = None
    process_walkthrough_id: str | None = None
    users: list[User] = Field(default_factory=list)
    agents: list[AgentInstanceRef] = Field(default_factory=list)

    class Settings:
        name = "threads"
        keep_nulls = False
        use_state_management = True
        state_management_replace_objects = True
        indexes = [
            IndexModel([("created_at", ASCENDING)]),
            IndexModel([("process_walkthrough_id", ASCENDING)]),
            IndexModel([(_AGENT_ID_PATH, ASCENDING), (_AGENT_CLASS_PATH, ASCENDING)]),
            IndexModel([(_USER_ID_PATH, ASCENDING), ("created_at", DESCENDING)]),
            IndexModel([(_USER_ID_PATH, ASCENDING), ("name", ASCENDING)]),
        ]

    @classmethod
    @trace_fn
    async def create_thread(
        cls, name: str, users: list[User], agents: list[AgentInstanceRef], thread_id: ObjectId | None = None
    ) -> Self:
        thread = cls(id=thread_id or ObjectId(), name=name, users=users, agents=agents, created_at=datetime.now())
        return await thread.insert()

    @classmethod
    @trace_fn
    async def get_or_create_thread_with_id(
        cls, name: str, thread_id: ObjectId, agent: AgentInstanceRef, users: list[User] | None = None
    ) -> Self:
        """The thread every run of one schedule fires into, created on its first run.

        The id is stored on the schedule rather than looked up by field, so two replicas racing a handover converge
        on the same document instead of creating a second thread. `users` are the members it is created with: none
        for a system schedule, the owner for a personal one, which never changes owner.
        """
        existing = await cls.get(thread_id)
        if existing:
            return existing
        return await cls.create_thread(name, users=users or [], agents=[agent], thread_id=thread_id)

    @classmethod
    @trace_fn
    async def rename_if_exists(cls, thread_id: ObjectId, name: str) -> None:
        """Renames the thread, or does nothing when it has not been created yet; one `$set`, no read."""
        await cls.find({"_id": thread_id}).update({"$set": {"name": name}})

    @staticmethod
    def scheduled_thread_id(agent: AgentInstanceRef) -> ObjectId:
        """The deterministic thread id of a profile's scheduled runs.

        Keyed with the instance's config encryption key: clients name new threads themselves, so an id anyone
        can compute would let them create the thread before the first run and be a member of every run after it.

        An ObjectId normally encodes its creation time in the leading bytes; this one does not, so read
        a scheduled thread's age from `created_at` and never from its id.
        """
        key = SecretEncryptionService.from_settings().derived_key(_SCHEDULED_THREAD_KEY_DOMAIN)
        digest = hmac.new(key, f"{agent.agent_class}/{agent.agent_id}".encode(), hashlib.sha256).digest()
        return ObjectId(digest[:12])

    @staticmethod
    def schedule_thread_id(schedule_id: str) -> ObjectId:
        """The thread id of a schedule's runs, keyed like `scheduled_thread_id` and for the same reason.

        The schedule id is returned by the API, so a plain hash of it would let anyone create the thread before the
        first run and be a member of every run after it (aihub-core-private#377).
        """
        key = SecretEncryptionService.from_settings().derived_key(_SCHEDULE_THREAD_KEY_DOMAIN)
        digest = hmac.new(key, f"schedule/{schedule_id}".encode(), hashlib.sha256).digest()
        return ObjectId(digest[:12])

    @classmethod
    @trace_fn
    async def create_process_thread(
        cls,
        name: str,
        agent: AgentInstanceRef,
        thread_id: ObjectId,
        process_class: str,
        process_id: str,
        process_walkthrough_id: str,
    ) -> Self:
        thread = cls(
            id=thread_id,
            name=name,
            users=[],
            agents=[agent],
            process_class=process_class,
            process_id=process_id,
            process_walkthrough_id=process_walkthrough_id,
            created_at=datetime.now(),
        )
        return await thread.insert()

    @classmethod
    @trace_fn
    async def get_thread_by_id(cls, thread_id: str) -> Self:
        """The thread with `thread_id`; raises `DocumentNotFound` when there is none."""
        thread = await cls.get(ObjectId(thread_id))
        if thread is None:
            raise DocumentNotFound(f"Thread {thread_id} not found")
        return thread

    @classmethod
    @trace_fn
    async def get_threads_by_user(cls, user_id: str) -> list[Self]:
        return await cls.find({_USER_ID_PATH: user_id}).to_list()

    @staticmethod
    def _filter_criteria(filters: ThreadFilters | None) -> dict[str, Any]:
        if not filters:
            return {}
        criteria: dict[str, Any] = {}
        if filters.search:
            criteria["name"] = {"$regex": re.escape(filters.search), "$options": "i"}
        if filters.agent_id:
            criteria[_AGENT_ID_PATH] = filters.agent_id
        if filters.thread_ids is not None:
            criteria["_id"] = {"$in": [ObjectId(thread_id) for thread_id in filters.thread_ids]}
        created_at: dict[str, datetime] = {}
        if filters.from_date is not None:
            created_at["$gte"] = filters.from_date
        if filters.to_date is not None:
            created_at["$lte"] = filters.to_date
        if created_at:
            criteria["created_at"] = created_at
        return criteria

    @classmethod
    @trace_fn
    async def count_threads_by_user(cls, user_id: str, filters: ThreadFilters | None = None) -> int:
        """Count the total number of threads that include the specified user."""
        return await cls.find({_USER_ID_PATH: user_id, **cls._filter_criteria(filters)}).count()

    @classmethod
    @trace_fn
    async def count_threads_by_agent(
        cls, agent_class: str, agent_id: str, user_id: str, filters: ThreadFilters | None = None
    ) -> int:
        """Count the user's threads that include the specified agent."""
        criteria = {
            **cls._agent_criteria(agent_class, agent_id),
            _USER_ID_PATH: user_id,
            **cls._filter_criteria(filters),
        }
        return await cls.find(criteria).count()

    @classmethod
    @trace_fn
    async def get_paginated_threads_by_user(
        cls,
        user_id: str,
        skip: int = 0,
        limit: int = 20,
        sort_by: str = "created_at",
        sort_order: SortOrder = SortOrder.DESCENDING,
        filters: ThreadFilters | None = None,
    ) -> list[Self]:
        """Get a paginated list of threads that include the specified user."""
        query = cls.find({_USER_ID_PATH: user_id, **cls._filter_criteria(filters)})
        return await query.sort(cls.get_order_by(sort_by, sort_order)).skip(skip).limit(limit).to_list()

    @staticmethod
    def get_order_by(sort_by: str, sort_order: int) -> str:
        field_mapping = {
            "created_at": "created_at",
            "name": "name",
        }

        if sort_by in field_mapping:
            prefix = "-" if sort_order == -1 else ""
            return f"{prefix}{field_mapping[sort_by]}"
        return "-created_at"

    @staticmethod
    def _agent_criteria(agent_class: str, agent_id: str) -> dict[str, Any]:
        """Matches what MongoEngine's `agents__agent_id=..., agents__agent_class=...` did: each on any member."""
        return {_AGENT_ID_PATH: agent_id, _AGENT_CLASS_PATH: agent_class}

    @classmethod
    @trace_fn
    async def get_paginated_threads_by_agent(
        cls,
        agent_class: str,
        agent_id: str,
        user_id: str,
        skip: int = 0,
        limit: int = 20,
        filters: ThreadFilters | None = None,
    ) -> list[Self]:
        """Get a page of the user's threads that include the specified agent."""
        criteria = {
            **cls._agent_criteria(agent_class, agent_id),
            _USER_ID_PATH: user_id,
            **cls._filter_criteria(filters),
        }
        return await cls.find(criteria).sort("-created_at").skip(skip).limit(limit).to_list()

    @classmethod
    @trace_fn
    async def get_threads_by_users(cls, user_ids: list[str]) -> list[Self]:
        return await cls.find({_USER_ID_PATH: {"$in": user_ids}}).to_list()

    @classmethod
    @trace_fn
    async def get_threads_by_agent(cls, agent_class: str, agent_id: str) -> list[Self]:
        return await cls.find(cls._agent_criteria(agent_class, agent_id)).to_list()

    @classmethod
    @trace_fn
    async def get_thread_ids_for_user(cls, user_id: str) -> list[str]:
        collection = cls.get_pymongo_collection()
        return [str(row["_id"]) async for row in collection.find({_USER_ID_PATH: user_id}, {"_id": 1})]

    @staticmethod
    async def within_token_scope(
        thread_id: str, stored_agents: list[tuple[str, str]], token_scope: list[str] | None
    ) -> bool:
        """Whether an API token's scope reaches every agent of a thread: those stored on it and every agent with an
        event in it, since reading the thread shows what each of them said. A scope reaching every agent, as full
        access does, skips the event lookup, which runs off the event loop because MongoEngine blocks."""
        if AccessChecker.scope_permits_every_agent(token_scope):
            return True
        if not AccessChecker.scope_permits_agents(token_scope, stored_agents):
            return False
        speakers = await asyncio.to_thread(PersistedAgentEventEntity.agents_by_thread, [thread_id])
        return AccessChecker.scope_permits_agents(token_scope, speakers.get(thread_id, []))

    @classmethod
    @trace_fn
    async def get_thread_agents_for_user(cls, user_id: str) -> dict[str, list[tuple[str, str]]]:
        """Each of the user's thread ids with the ``(agent_class, agent_id)`` of its agents, read without loading the
        threads, so a scoped API token's listing can drop the threads holding an agent outside its scope."""
        collection = cls.get_pymongo_collection()
        rows = collection.find({_USER_ID_PATH: user_id}, {"_id": 1, "agents.agent_class": 1, "agents.agent_id": 1})
        return {
            str(row["_id"]): [(agent["agent_class"], agent["agent_id"]) for agent in row.get("agents", [])]
            async for row in rows
        }

    @classmethod
    @trace_fn
    async def update_thread_name(cls, thread_id: str, name: str) -> Self:
        thread = await cls.get_thread_by_id(thread_id)
        thread.name = name
        await thread.save_changes()
        return thread

    @classmethod
    @trace_fn
    async def add_user_to_thread(cls, thread_id: str, user: User) -> Self:
        thread = await cls.get_thread_by_id(thread_id)
        thread.users.append(user)
        await thread.save_changes()
        return thread

    @classmethod
    @trace_fn
    async def add_agent_to_thread(cls, thread_id: str, agent: AgentInstanceRef) -> Self:
        thread = await cls.get_thread_by_id(thread_id)
        thread.agents.append(agent)
        await thread.save_changes()
        return thread

    @classmethod
    @trace_fn
    async def remove_user_from_thread(cls, thread_id: str, user_id: str) -> Self:
        thread = await cls.get_thread_by_id(thread_id)
        thread.users = [user for user in thread.users if user.user_id != user_id]
        await thread.save_changes()
        return thread

    @classmethod
    @trace_fn
    async def remove_agent_from_thread(cls, thread_id: str, agent_class: str, agent_id: str) -> Self:
        thread = await cls.get_thread_by_id(thread_id)
        thread.agents = [
            agent for agent in thread.agents if agent.agent_id != agent_id and agent.agent_class != agent_class
        ]
        await thread.save_changes()
        return thread

    @trace_fn
    async def claim_for_process(self, process_class: str, process_id: str, process_walkthrough_id: str) -> Self:
        self.process_class = process_class
        self.process_id = process_id
        self.process_walkthrough_id = process_walkthrough_id
        await self.save_changes()
        return self

    @classmethod
    @trace_fn
    async def delete_thread(cls, thread_id: str) -> Self:
        thread = await cls.get_thread_by_id(thread_id)
        await thread.delete()
        return thread
