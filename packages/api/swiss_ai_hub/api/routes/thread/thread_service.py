import asyncio
import logging
from datetime import UTC, datetime
from typing import Annotated

from beanie.exceptions import DocumentNotFound
from bson import ObjectId
from cachetools import TTLCache
from fastapi import HTTPException
from mongoengine import DoesNotExist
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.identity.tenant_identity import TenantIdentity
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.auth.realm_roles import SYS_ADMIN_ROLE
from swiss_ai_hub.core.events.agent import (
    HumanInTheLoopRequestEvent,
    RecordsExtractedEvent,
)
from swiss_ai_hub.core.generative_ai import ExtractedTableFile, ExtractionFileStore
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.infrastructure import trace_fn
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity import UserTenantRoleEntity
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.persistence.messaging.entities.thread_entity import AgentInstanceRef, ThreadEntity, User
from swiss_ai_hub.core.persistence.messaging.entities.types.thread_filters import ThreadFilters
from swiss_ai_hub.core.persistence.messaging.entities.types.thread_sort import SortOrder

from swiss_ai_hub.api.routes.agent.dto.agent_identifier import AgentIdentifier
from swiss_ai_hub.api.routes.agent.dto.minimal_agent_instance_dto import MinimalAgentInstanceDTO
from swiss_ai_hub.api.routes.file.dto.signed_url_dto import SignedUrlDto
from swiss_ai_hub.api.routes.openai.dto.history_response import HistoryResponse
from swiss_ai_hub.api.routes.thread.conversation_history_projector import ConversationHistoryProjector
from swiss_ai_hub.api.routes.thread.dto.open_chat_hitl_response import OpenChatHitlResponse
from swiss_ai_hub.api.routes.thread.dto.statistics.calculated_thread_stats import CalculatedThreadStats
from swiss_ai_hub.api.routes.thread.dto.statistics.display_statistics import DisplayStatistics
from swiss_ai_hub.api.routes.thread.dto.statistics.intermediate_display_stats import IntermediateDisplayStats
from swiss_ai_hub.api.routes.thread.dto.statistics.processed_run_results import ProcessedRunResults
from swiss_ai_hub.api.routes.thread.dto.statistics.run_statistics import RunStatistics
from swiss_ai_hub.api.routes.thread.dto.thread_agent_dto import ThreadAgentDTO
from swiss_ai_hub.api.routes.thread.dto.thread_dto import ThreadDTO
from swiss_ai_hub.api.routes.thread.thread_access import ThreadAccess
from swiss_ai_hub.api.routes.user.dto.minimal_user_dto import MinimalUserDTO
from swiss_ai_hub.api.routes.user.user_service import UserService

logger = logging.getLogger(__name__)

_MINIMAL_AGENT_DTO_CACHE: TTLCache[tuple[str, str, LocaleHandler], asyncio.Task[MinimalAgentInstanceDTO | None]] = (
    TTLCache(maxsize=128, ttl=60)
)


class ThreadService:
    """
    A service layer that handles business logic for thread operations.
    """

    @staticmethod
    async def validate_users_have_agent_access(
        user_ids: list[str],
        agents: list[tuple[str, str]],
        tenant: TenantIdentity,
    ) -> None:
        sys_admin_ids = await KeycloakAdminService.get_user_ids_with_realm_role(SYS_ADMIN_ROLE)
        for user_id in user_ids:
            if not await KeycloakAdminService.is_user_member_of_tenant(user_id, tenant.id):
                raise HTTPException(status_code=404, detail=f"User {user_id} not found in tenant")

            user_roles = UserTenantRoleEntity.get_roles_for_user_in_tenant(user_id, tenant.id)
            access_rules = RoleEntity.get_access_rules_for_roles(user_roles, tenant.id)
            access_checker = AccessChecker(
                list(access_rules),
                tenant_access_rules=tenant.access_rules,
                is_sys_admin=user_id in sys_admin_ids,
            )

            for agent_class, agent_id in agents:
                if not access_checker.has_access_to_agent(agent_class, agent_id):
                    raise HTTPException(
                        status_code=403,
                        detail=f"User {user_id} does not have access to agent {agent_class}:{agent_id}",
                    )

    @staticmethod
    @trace_fn
    async def create_thread(
        name: str,
        user_ids: list[str],
        t: LocaleHandler,
        agent_dtos: list[ThreadAgentDTO] | None = None,
    ) -> ThreadDTO:
        users = [User(user_id=user_id) for user_id in user_ids]
        agents = [
            AgentInstanceRef(agent_id=agent.agent_id, agent_class=agent.agent_class) for agent in (agent_dtos or [])
        ]
        created_thread = await ThreadEntity.create_thread(name=name, users=users, agents=agents)
        return await ThreadService.thread_response_from_entity(created_thread, t)

    @staticmethod
    @trace_fn
    async def get_thread_by_id(
        thread_id: str,
        t: LocaleHandler,
    ) -> ThreadDTO:
        if not ObjectId.is_valid(thread_id):
            raise ValueError("Invalid thread_id provided.")
        thread = await ThreadEntity.get_thread_by_id(thread_id)
        return await ThreadService.thread_response_from_entity(thread, t)

    @staticmethod
    @trace_fn
    async def get_or_create_thread_to_post_in(
        thread_id: str,
        user: UserIdentity,
        agent: AgentInstanceRef,
        t: LocaleHandler,
    ) -> ThreadDTO:
        """The thread an event is posted into, started for the caller when the id is new.

        Clients name a new conversation's thread themselves (the OpenWebUI pipe derives it from the chat id),
        so an unknown id is created rather than refused. A profile's scheduled-run thread id cannot be claimed
        this way because it is keyed with a secret only the instance holds.
        """
        try:
            thread = await ThreadService.get_thread_by_id(thread_id, t=t)
        except DocumentNotFound:
            await ThreadEntity.create_thread(
                "chat", users=[User(user_id=user.id)], agents=[agent], thread_id=ObjectId(thread_id)
            )
            thread = await ThreadService.get_thread_by_id(thread_id, t=t)
        await ThreadAccess.ensure_can_post(thread, user)
        return thread

    @staticmethod
    @trace_fn
    async def get_paginated_threads_for_user(
        user_id: str,
        t: LocaleHandler,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "created_at",
        sort_order: SortOrder = SortOrder.DESCENDING,
        search: str | None = None,
        agent_id: str | None = None,
        status: str | None = None,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        token_scope: list[str] | None = None,
    ) -> tuple[int, list[ThreadDTO]]:
        """Returns a paginated list of threads that the user is a member of and the token's scope reaches."""
        skip = (page - 1) * page_size
        thread_ids = await ThreadService._listable_thread_ids(user_id, token_scope, status)
        if thread_ids is not None and not thread_ids:
            return 0, []

        filters = ThreadFilters(
            search=search,
            agent_id=agent_id,
            thread_ids=thread_ids,
            from_date=from_date,
            to_date=to_date,
        )

        total = await ThreadEntity.count_threads_by_user(user_id, filters=filters)
        threads = await ThreadEntity.get_paginated_threads_by_user(
            user_id, skip=skip, limit=page_size, sort_by=sort_by, sort_order=sort_order, filters=filters
        )
        thread_dtos = await asyncio.gather(
            *(ThreadService.thread_response_from_entity(thread, t) for thread in threads)
        )
        return total, thread_dtos

    @staticmethod
    @trace_fn
    async def get_paginated_threads_for_agent(
        agent_class: str,
        agent_id: str,
        user_id: str,
        t: LocaleHandler,
        page: int = 1,
        page_size: int = 20,
        token_scope: list[str] | None = None,
    ) -> tuple[int, list[ThreadDTO]]:
        """Returns a page of the user's threads that a specific agent is part of and the token's scope reaches."""
        skip = (page - 1) * page_size
        thread_ids = await ThreadService.thread_ids_in_token_scope(user_id, token_scope)
        if thread_ids is not None and not thread_ids:
            return 0, []
        filters = ThreadFilters(thread_ids=thread_ids)
        total = await ThreadEntity.count_threads_by_agent(agent_class, agent_id, user_id, filters=filters)
        threads = await ThreadEntity.get_paginated_threads_by_agent(
            agent_class, agent_id, user_id, skip=skip, limit=page_size, filters=filters
        )
        thread_dtos = await asyncio.gather(
            *(ThreadService.thread_response_from_entity(thread, t) for thread in threads)
        )
        return total, thread_dtos

    @staticmethod
    async def thread_ids_in_token_scope(user_id: str, token_scope: list[str] | None) -> list[str] | None:
        """The user's threads whose agents all lie within a token's scope, both those stored on the thread and those
        with an event in it. None when the scope reaches every agent and so every thread; listing then needs no id
        filter."""
        if AccessChecker.scope_permits_every_agent(token_scope):
            return None
        candidates = ThreadService._threads_within(token_scope, await ThreadEntity.get_thread_agents_for_user(user_id))
        speakers = await asyncio.to_thread(PersistedAgentEventEntity.agents_by_thread, candidates)
        return ThreadService._threads_within(
            token_scope, {thread_id: speakers.get(thread_id, []) for thread_id in candidates}
        )

    @staticmethod
    def _threads_within(token_scope: list[str] | None, agents_by_thread: dict[str, list[tuple[str, str]]]) -> list[str]:
        """The threads whose agents all lie within the scope. Each distinct agent is checked once, since an owner's
        threads mostly share the same few agents."""
        permitted = AccessChecker.scope_permitted_agents(
            token_scope, (agent for agents in agents_by_thread.values() for agent in agents)
        )
        return [thread_id for thread_id, agents in agents_by_thread.items() if permitted.issuperset(agents)]

    @staticmethod
    async def _listable_thread_ids(user_id: str, token_scope: list[str] | None, status: str | None) -> list[str] | None:
        """The ids a user's thread listing is narrowed to by token scope and run status, or None for no limit."""
        thread_ids = await ThreadService.thread_ids_in_token_scope(user_id, token_scope)
        if not status or (thread_ids is not None and not thread_ids):
            return thread_ids
        candidates = thread_ids if thread_ids is not None else await ThreadEntity.get_thread_ids_for_user(user_id)
        return PersistedAgentEventEntity.thread_ids_by_status(status, thread_ids=candidates)

    @staticmethod
    @trace_fn
    async def add_agent_to_thread(
        thread_id: str,
        agent_id: str,
        agent_class: str,
        t: LocaleHandler,
    ) -> ThreadDTO:
        agent = AgentInstanceRef(agent_id=agent_id, agent_class=agent_class)
        thread = await ThreadEntity.add_agent_to_thread(thread_id, agent)
        return await ThreadService.thread_response_from_entity(thread, t)

    @staticmethod
    @trace_fn
    async def thread_as_message_history(
        thread_id: str,
        *,
        primary_agent_class: str | None = None,
        primary_agent_id: str | None = None,
    ) -> HistoryResponse:
        persisted_events = PersistedAgentEventEntity.conversation_events_for_thread(thread_id)
        return HistoryResponse(
            messages=ConversationHistoryProjector.project(
                persisted_events,
                primary_agent_class=primary_agent_class,
                primary_agent_id=primary_agent_id,
            )
        )

    @staticmethod
    @trace_fn
    def get_open_chat_hitl(thread_id: str) -> OpenChatHitlResponse:
        """
        Returns the oldest open chat HITL request for a thread, if any.

        A chat HITL is open when it has not been responded to. Only HITL requests
        with hitl_type == "chat" are considered.
        """
        open_entities = PersistedAgentEventEntity.open_human_in_the_loop_requests_for_thread(thread_id)
        for request in (HumanInTheLoopRequestEvent.deserialize_event(entity.event_data) for entity in open_entities):
            if request.hitl_type == "chat":
                return OpenChatHitlResponse(has_open_chat_hitl=True, hitl_request=request)

        return OpenChatHitlResponse(has_open_chat_hitl=False, hitl_request=None)

    @staticmethod
    @trace_fn
    async def extracted_table_download_url(
        thread_id: Annotated[str, "The thread the extraction answered in"],
        extraction_id: Annotated[str, "The extraction whose whole table to download"],
    ) -> SignedUrlDto:
        """A presigned link to the whole table of an extraction in the thread; events only carry a preview.

        The table is looked up in the thread's own events, so access to the thread is access to its tables, and only
        extraction tables are signed: an event naming any other object is not a table of this thread.
        """
        table = await asyncio.to_thread(ThreadService._extracted_table_file, thread_id, extraction_id)
        if table is None:
            raise HTTPException(status_code=404, detail="No extracted table with this id in the thread")
        if not await ExtractionFileStore.exists(table):
            raise HTTPException(
                status_code=410,
                detail="The extracted table is no longer stored: tables are deleted after 7 days. Run the extraction "
                "again to get a new one.",
            )
        return SignedUrlDto(url=ExtractionFileStore.download_url(table))

    @staticmethod
    def _extracted_table_file(thread_id: str, extraction_id: str) -> ExtractedTableFile | None:
        """The file of the extraction's latest answer: a sample first, every document once the user confirms."""
        stored = [
            entity.event_data["file"]
            for entity in PersistedAgentEventEntity.display_events_for_thread(
                thread_id, event_name=RecordsExtractedEvent.__name__
            )
            if entity.event_data.get("extraction_id") == extraction_id and entity.event_data.get("file")
        ]
        if not stored:
            return None
        table = ExtractedTableFile.model_validate(stored[-1])
        return table if ExtractionFileStore.holds(table) else None

    @staticmethod
    @trace_fn
    async def remove_agent_from_thread(
        thread_id: str,
        agent_class: str,
        agent_id: str,
        t: LocaleHandler,
    ) -> ThreadDTO:
        thread = await ThreadEntity.remove_agent_from_thread(thread_id, agent_class, agent_id)
        return await ThreadService.thread_response_from_entity(thread, t)

    @staticmethod
    @trace_fn
    async def add_user_to_thread(
        thread_id: str,
        user_id: str,
        t: LocaleHandler,
    ) -> ThreadDTO:
        user = User(user_id=user_id)
        thread = await ThreadEntity.add_user_to_thread(thread_id, user)
        return await ThreadService.thread_response_from_entity(thread, t)

    @staticmethod
    @trace_fn
    async def remove_user_from_thread(thread_id: str, user_id: str, t: LocaleHandler) -> ThreadDTO:
        thread = await ThreadEntity.remove_user_from_thread(thread_id, user_id)
        return await ThreadService.thread_response_from_entity(thread, t)

    @staticmethod
    @trace_fn
    async def delete_thread(thread_id: str, t: LocaleHandler) -> ThreadDTO:
        thread = await ThreadEntity.delete_thread(thread_id)
        return await ThreadService.thread_response_from_entity(thread, t)

    @staticmethod
    @trace_fn
    async def _fetch_minimal_agent_dto(
        agent_class: str, agent_id: str, t: LocaleHandler
    ) -> MinimalAgentInstanceDTO | None:
        """
        Fetches agent details and converts to MinimalAgentInstanceDTO.
        Returns None if the agent cannot be found or fetching fails.

        Caches the lookup task rather than its result: the threads of one page are built concurrently, and caching only
        the result let every thread that shares an agent miss the cache while the first lookup was still waiting.
        """
        key = (agent_class, agent_id, t)
        lookup = _MINIMAL_AGENT_DTO_CACHE.get(key)
        if lookup is None:
            lookup = asyncio.create_task(ThreadService._load_minimal_agent_dto(agent_class, agent_id, t))
            lookup.add_done_callback(lambda done: ThreadService._forget_failed_lookup(key, done))
            _MINIMAL_AGENT_DTO_CACHE[key] = lookup
        # Shielded: one cancelled request must not cancel the lookup that other threads of the page are waiting for.
        return await asyncio.shield(lookup)

    @staticmethod
    def _forget_failed_lookup(
        key: tuple[str, str, LocaleHandler], done: asyncio.Task[MinimalAgentInstanceDTO | None]
    ) -> None:
        """Drops a cancelled or failed lookup, so the next caller retries it instead of inheriting the failure."""
        if (done.cancelled() or done.exception() is not None) and _MINIMAL_AGENT_DTO_CACHE.get(key) is done:
            del _MINIMAL_AGENT_DTO_CACHE[key]

    @staticmethod
    async def _load_minimal_agent_dto(
        agent_class: str, agent_id: str, t: LocaleHandler
    ) -> MinimalAgentInstanceDTO | None:
        try:
            from swiss_ai_hub.api.routes.agent.agent_service import AgentService

            return await AgentService.get_minimal_agent_instance(agent_class, agent_id, t)
        except DoesNotExist:
            logger.warning(f"Agent not found: {agent_class}/{agent_id}")
            return None
        except Exception as e:
            logger.exception(f"Error fetching agent {agent_class}/{agent_id}: {e}")
            return None

    @staticmethod
    @trace_fn
    async def _process_aggregated_runs(aggregated_runs: list[dict], t: "LocaleHandler") -> ProcessedRunResults:
        """
        Processes raw aggregation results into intermediate display statistics
        and collects unique participating agent identifiers.
        """
        results = ProcessedRunResults()

        for run_data in aggregated_runs:
            display_id = run_data.get("display_id")
            if not display_id:
                logger.warning(f"Skipping run with missing display_id: {run_data.get('run_id')}")
                continue

            if display_id not in results.display_aggregates:
                results.display_aggregates[display_id] = IntermediateDisplayStats(display_id=display_id)
            display_agg = results.display_aggregates[display_id]

            display_agg.update_from_run_data(run_data)
            await ThreadService._add_run_statistics(display_agg, run_data, t)
            results.participating_agent_ids.update(ThreadService._participating_agents(run_data))

        return results

    @staticmethod
    async def _add_run_statistics(display_agg: IntermediateDisplayStats, run_data: dict, t: "LocaleHandler") -> None:
        """Adds the run's statistics under the agent that started it; a run whose agent is gone is left out."""
        start_agent_class = run_data.get("start_agent_class")
        start_agent_id = run_data.get("start_agent_id")
        run_agent_dto = await ThreadService._fetch_minimal_agent_dto(start_agent_class, start_agent_id, t)
        if not run_agent_dto:
            logger.warning(
                f"RunStatistics DTO skipped for run {run_data.get('run_id')} because starting agent "
                f"{start_agent_class}/{start_agent_id} could not be fetched."
            )
            return
        try:
            display_agg.add_run_dto(RunStatistics.from_run_data(run_data, run_agent_dto))
        except Exception as e:
            # Log validation or other errors during DTO creation
            logger.exception(f"Error creating RunStatistics DTO for run {run_data.get('run_id')}: {e}")

    @staticmethod
    def _participating_agents(run_data: dict) -> set[AgentIdentifier]:
        """The agent instances that took part in the run.

        A user's own messages are published as the "UserAgent", which is no agent instance to look up.
        """
        return {
            AgentIdentifier(agent_class=agent_info["agent_class"], agent_id=agent_info["agent_id"])
            for agent_info in run_data.get("participating_agents_in_run", [])
            if agent_info.get("agent_class") and agent_info.get("agent_id") and agent_info["agent_class"] != "UserAgent"
        }

    @staticmethod
    @trace_fn
    def _calculate_overall_thread_stats(
        display_aggregates: dict[str, IntermediateDisplayStats],
    ) -> CalculatedThreadStats:
        """
        Calculates overall thread statistics by summing up intermediate display stats.
        """
        stats = CalculatedThreadStats()  # Initialize the stats container
        if not display_aggregates:
            return stats  # Return default empty stats if no aggregates

        all_start_times: list[datetime] = []
        all_end_times: list[datetime] = []

        for agg in display_aggregates.values():
            stats.num_events += agg.n_events
            stats.num_turns += agg.start_events
            stats.llm_cost += agg.llm_cost
            # Sum up individual event counts for overall flags
            stats.has_errors = stats.has_errors or (agg.exception_events > 0)
            stats.is_hitl = stats.is_hitl or (agg.hitl_request_events > 0)
            stats.open_hitl = stats.open_hitl or agg.open_hitl
            stats.is_bitl = stats.is_bitl or (agg.bitl_request_events > 0)
            stats.open_bitl = stats.open_bitl or agg.open_bitl
            stats.is_aitl = stats.is_aitl or (agg.aitl_request_events > 0)
            stats.open_aitl = stats.open_aitl or agg.open_aitl
            stats.has_timeouts = stats.has_timeouts or agg.has_timeouts
            stats.has_pending = stats.has_pending or (agg.start_events > (agg.stop_events + agg.exception_events))

            if agg.first_event_time:
                all_start_times.append(agg.first_event_time)
            if agg.latest_event_time:
                all_end_times.append(agg.latest_event_time)

        # Calculate overall timing
        if all_start_times:
            stats.first_interaction_dt = min(all_start_times)
        if all_end_times:
            stats.latest_interaction_dt = max(all_end_times)
        if stats.first_interaction_dt and stats.latest_interaction_dt:
            stats.duration = (stats.latest_interaction_dt - stats.first_interaction_dt).total_seconds()

        return stats

    @staticmethod
    @trace_fn
    async def thread_response_from_entity(entity: ThreadEntity, t: "LocaleHandler") -> ThreadDTO:
        """
        Constructs the comprehensive ThreadDTO from a ThreadEntity, including
        aggregated event statistics and participating agent/user information.
        """
        # 1. Fetch initial users and agents associated directly with the thread
        #    Leverages the cached agent fetcher.
        initial_agent_dtos: list[MinimalAgentInstanceDTO] = []
        for agent_ref in entity.agents:
            dto = await ThreadService._fetch_minimal_agent_dto(agent_ref.agent_class, agent_ref.agent_id, t)
            if dto:
                initial_agent_dtos.append(dto)

        user_dtos: list[MinimalUserDTO] = []
        for user_ref in entity.users:
            try:
                user_dto = await UserService.get_user_by_oid(user_ref.user_id)
                if user_dto:
                    user_dtos.append(user_dto)
            except Exception as e:
                logger.warning(f"Could not fetch user {user_ref.user_id}: {e}")

        response = ThreadDTO(
            id=str(entity.id),
            created_at=(
                entity.created_at.replace(tzinfo=UTC) if entity.created_at.tzinfo is None else entity.created_at
            )
            .isoformat()
            .replace("+00:00", "Z"),
            name=entity.name,
            users=user_dtos,
            agents=sorted(initial_agent_dtos, key=lambda a: (a.agent_class, a.agent_id)),
            process_class=entity.process_class,
            process_id=entity.process_id,
            process_walkthrough_id=entity.process_walkthrough_id,
        ).with_stored_agents([(agent.agent_class, agent.agent_id) for agent in entity.agents])

        # 2. Get aggregated run statistics from the database
        try:
            aggregated_runs: list[dict] = PersistedAgentEventEntity.get_aggregated_run_statistics(str(entity.id))
        except Exception as e:
            logger.exception(f"Failed to get aggregated run statistics for thread {entity.id}: {e}")
            return response

        if not aggregated_runs:
            return response

        # 3. Process raw run data into intermediate structures
        processed_results = await ThreadService._process_aggregated_runs(aggregated_runs, t)

        # 4. Create final Display DTOs from intermediate aggregates
        final_display_dtos: list[DisplayStatistics] = []
        for intermediate_stat in processed_results.display_aggregates.values():
            try:
                display_dto = DisplayStatistics.from_intermediate(intermediate_stat)
                final_display_dtos.append(display_dto)
            except Exception as e:
                logger.exception(
                    f"Error creating DisplayStatistics DTO for display {intermediate_stat.display_id}: {e}"
                )

        min_utc_datetime = datetime.min.replace(tzinfo=UTC)

        def display_sort_key(display: DisplayStatistics) -> datetime:
            if display.started_at:
                try:
                    return datetime.fromisoformat(display.started_at.replace("Z", "+00:00"))
                except (ValueError, TypeError):
                    logger.warning(f"Could not parse display start time for sorting: {display.started_at}")
                    return min_utc_datetime
            return min_utc_datetime

        response.displays = sorted(final_display_dtos, key=display_sort_key)

        # 5. Fetch DTOs for all unique participating agents
        final_participating_agents: list[MinimalAgentInstanceDTO] = []
        for agent_id in processed_results.participating_agent_ids:
            dto = await ThreadService._fetch_minimal_agent_dto(agent_id.agent_class, agent_id.agent_id, t)
            if dto:
                final_participating_agents.append(dto)

        response.participating_agents = sorted(final_participating_agents, key=lambda a: (a.agent_class, a.agent_id))

        # 6. Calculate overall thread statistics
        overall_stats: CalculatedThreadStats = ThreadService._calculate_overall_thread_stats(
            processed_results.display_aggregates
        )

        # 7. Populate the response DTO with overall statistics
        response.num_events = overall_stats.num_events
        response.num_turns = overall_stats.num_turns
        response.has_pending = overall_stats.has_pending
        response.has_errors = overall_stats.has_errors
        response.has_timeouts = overall_stats.has_timeouts
        response.is_hitl = overall_stats.is_hitl
        response.open_hitl = overall_stats.open_hitl
        response.is_bitl = overall_stats.is_bitl
        response.open_bitl = overall_stats.open_bitl
        response.is_aitl = overall_stats.is_aitl
        response.open_aitl = overall_stats.open_aitl
        response.llm_cost = overall_stats.llm_cost
        response.first_interaction = overall_stats.first_interaction
        response.latest_interaction = overall_stats.latest_interaction
        response.duration = overall_stats.duration

        return response
