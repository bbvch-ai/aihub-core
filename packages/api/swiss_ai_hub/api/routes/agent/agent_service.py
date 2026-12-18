import asyncio
import logging
import re
from collections.abc import Callable
from functools import partial
from typing import Annotated, Any

from bson import ObjectId
from fastapi import HTTPException
from nats.aio.client import Client as NATS
from pydantic import BaseModel
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.distributor import ExternalAgentEvent, ExternalAgentEventDistributor
from swiss_ai_hub.core.events import BaseEvent
from swiss_ai_hub.core.events.agent import (
    DisplayEvent,
    ExceptionEvent,
    HumanInTheLoopRequestEvent,
    HumanInTheLoopResponseEvent,
    StartEvent,
    StopEvent,
)
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.infrastructure import trace_fn
from swiss_ai_hub.core.persistence import AgentInstanceSummary, ScheduleEntity
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity
from swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity import UserTenantRoleEntity
from swiss_ai_hub.core.persistence.agents import AgentClassEntity
from swiss_ai_hub.core.persistence.agents.agent_config_entity_document import AgentConfigEntityDocument
from swiss_ai_hub.core.persistence.messaging.entities.thread_entity import AgentInstanceRef, ThreadEntity, User
from swiss_ai_hub.core.routes import ChatService, JsonResources, StreamingResources
from swiss_ai_hub.core.subscribers import AgentNCSubscriber
from swiss_ai_hub.core.topic_managers import AgentThreadTopicManager
from swiss_ai_hub.core.topics.agents import AgentInstanceTopic

from swiss_ai_hub.api.routes.agent.dto.agent_class_dto import AgentClassDTO
from swiss_ai_hub.api.routes.agent.dto.agent_instance_features_dto import AgentInstanceFeaturesDTO
from swiss_ai_hub.api.routes.agent.dto.agent_instance_list_item_dto import AgentInstanceListItemDTO
from swiss_ai_hub.api.routes.agent.dto.agent_instance_summary_dto import AgentInstanceSummaryDTO
from swiss_ai_hub.api.routes.agent.dto.create_agent_instance_request import CreateAgentInstanceRequest
from swiss_ai_hub.api.routes.agent.dto.full_agent_instance_dto import FullAgentInstanceDTO
from swiss_ai_hub.api.routes.agent.dto.minimal_agent_instance_dto import MinimalAgentInstanceDTO
from swiss_ai_hub.api.routes.thread.dto.thread_dto import ThreadDTO
from swiss_ai_hub.api.routes.thread.thread_service import ThreadService
from swiss_ai_hub.api.services.model_creation_service import ModelCreationService
from swiss_ai_hub.api.util.config_authorization_service import ConfigAuthorizationService
from swiss_ai_hub.api.util.config_secrets import ConfigSecrets
from swiss_ai_hub.api.util.instance_config_helper import InstanceConfigHelper
from swiss_ai_hub.api.util.instance_dto_builder import InstanceDtoBuilder
from swiss_ai_hub.api.util.model_limit_validator import ModelLimitValidator

logger = logging.getLogger(__name__)


class AgentService:
    """
    Provides functionality to retrieve and manage agent information from the database.
    Online status is determined by the AgentEndpointsDiscoveryService which periodically
    broadcasts NATS discovery requests and updates `last_discovered` timestamps.
    """

    @staticmethod
    @trace_fn
    async def get_minimal_agent_instance(agent_class: str, agent_id: str, t: LocaleHandler) -> MinimalAgentInstanceDTO:
        """Returns minimal details for an agent instance from database."""
        class_entity = await AgentClassEntity.get_by_agent_class(agent_class=agent_class)
        if class_entity is None:
            raise HTTPException(status_code=404, detail=f"Agent class {agent_class} not found.")

        config_entity = await AgentConfigEntityDocument.find_for_class_and_id(agent_class, agent_id)
        if config_entity is None:
            raise HTTPException(status_code=404, detail=f"Agent config {agent_class}/{agent_id} not found.")

        return MinimalAgentInstanceDTO.from_class_and_config(class_entity, config_entity, t)

    @staticmethod
    @trace_fn
    async def refuse_unsupported_response_schema(agent_class: str) -> None:
        """A caller who asked for a JSON shape must get it or an error, never prose from an agent that ignores it."""
        class_entity = await AgentClassEntity.get_by_agent_class(agent_class)
        if class_entity is None or not class_entity.supports_response_schema:
            raise HTTPException(
                status_code=400,
                detail=f"Agent class '{agent_class}' does not support a response schema (structured output).",
            )

    @staticmethod
    @trace_fn
    async def get_agent_instance(agent_class: str, agent_id: str, t: LocaleHandler) -> FullAgentInstanceDTO:
        """
        Returns details for a given agent instance from the database.
        Online status compares the class's last_discovered timestamp with the completed discovery rounds.
        """
        class_entity = await AgentClassEntity.get_by_agent_class(agent_class)
        if class_entity is None:
            raise HTTPException(status_code=404, detail=f"Agent class {agent_class} not found.")

        config_entity = await AgentConfigEntityDocument.find_for_class_and_id(agent_class, agent_id)
        if config_entity is None:
            raise HTTPException(status_code=404, detail=f"Agent instance {agent_class}/{agent_id} not found.")

        is_online = class_entity.is_online_since(await AgentClassEntity.online_threshold())
        return FullAgentInstanceDTO.from_class_and_config(class_entity, config_entity, t, is_online=is_online)

    @staticmethod
    @trace_fn
    async def get_all_agent_instances(
        t: LocaleHandler,
        online: bool | None = None,
        search: str | None = None,
        agent_class: str | None = None,
    ) -> list[FullAgentInstanceDTO]:
        """
        Returns all registered agent instances from the database.
        Online status is read once for the whole listing: a class is online while it has answered one of the
        last `DISCOVERY_MISSED_ROUNDS_BEFORE_OFFLINE` completed discovery rounds.
        """
        agents = []
        online_threshold = await AgentClassEntity.online_threshold()
        for class_entity in await AgentClassEntity.get_all():
            is_online = class_entity.is_online_since(online_threshold)
            if online is not None and is_online != online:
                continue
            if agent_class is not None and class_entity.agent_class != agent_class:
                continue

            configs = await AgentConfigEntityDocument.find_for_name(agent_class=class_entity.agent_class, name=search)
            for config_entity in configs:
                dto = InstanceDtoBuilder.build_or_skip(
                    lambda class_entity=class_entity, config_entity=config_entity, is_online=is_online: (
                        FullAgentInstanceDTO.from_class_and_config(class_entity, config_entity, t, is_online=is_online)
                    ),
                    kind="agent instance",
                    key=f"{class_entity.agent_class}/{getattr(config_entity, 'agent_id', '?')}",
                )
                if dto is not None:
                    agents.append(dto)
        return agents

    @staticmethod
    @trace_fn
    async def get_agent_instance_summaries(
        t: LocaleHandler, online: bool | None = None
    ) -> list[AgentInstanceSummaryDTO]:
        """Every registered agent instance by name only, grouped by class.

        For callers that go through all instances of the hub: `get_all_agent_instances` builds each one's form,
        events and workflow graph, which blocks the event loop for seconds on a hub with hundreds of instances.
        """
        online_threshold = await AgentClassEntity.online_threshold()
        classes = {
            class_entity.agent_class: class_entity
            for class_entity in await AgentClassEntity.get_all()
            if online is None or class_entity.is_online_since(online_threshold) == online
        }
        summaries_by_class = {agent_class: [] for agent_class in classes}
        for summary in await AgentConfigEntityDocument.find_summaries(list(classes)):
            summaries_by_class[summary.agent_class].append(
                AgentInstanceSummaryDTO.from_class_and_summary(classes[summary.agent_class], summary, t)
            )
        return [summary for summaries in summaries_by_class.values() for summary in summaries]

    @staticmethod
    @trace_fn
    async def get_online_agent_instance_features(t: LocaleHandler) -> list[AgentInstanceFeaturesDTO]:
        """Every online agent instance with the chat features it offers, for the sync after each discovery round.

        Reads names and raw configurations only: building every full profile there blocked the event loop for
        seconds each round on a hub with hundreds of instances.
        """
        online_threshold = await AgentClassEntity.online_threshold()
        classes = {
            class_entity.agent_class: class_entity
            for class_entity in await AgentClassEntity.get_all()
            if class_entity.is_online_since(online_threshold)
        }
        return [
            AgentInstanceFeaturesDTO.from_class_and_summary(classes[summary.agent_class], summary, t)
            for summary in await AgentConfigEntityDocument.find_config_summaries(list(classes))
        ]

    @staticmethod
    @trace_fn
    async def get_agent_instance_page(
        t: LocaleHandler,
        access_checker: AccessChecker,
        *,
        page: int,
        page_size: int,
        online: bool | None = None,
        agent_class: str | None = None,
        search: str | None = None,
    ) -> tuple[dict[str, int], list[AgentInstanceListItemDTO]]:
        """One page of the instances the caller may see, ordered by class, name and ID, with the count per class.

        Filters on the lightweight summaries, so the instances the caller cannot see and those on other pages
        cost only their summary. A record that fails to build is skipped and logged: its page comes back one
        short, and the counts still include it.
        """
        online_threshold = await AgentClassEntity.online_threshold()
        classes: dict[str, tuple[AgentClassEntity, bool]] = {}
        for class_entity in await AgentClassEntity.get_all():
            is_online = class_entity.is_online_since(online_threshold)
            if agent_class in (None, class_entity.agent_class) and online in (None, is_online):
                classes[class_entity.agent_class] = (class_entity, is_online)
        visible = [
            summary
            for summary in await AgentConfigEntityDocument.find_summaries(list(classes), search)
            if access_checker.has_access_to_agent(summary.agent_class, summary.agent_id)
        ]
        visible.sort(key=lambda summary: AgentService._list_order(summary, t))
        counts: dict[str, int] = {}
        for summary in visible:
            counts[summary.agent_class] = counts.get(summary.agent_class, 0) + 1

        start = (page - 1) * page_size
        items = []
        for summary in visible[start : start + page_size]:
            class_entity, is_online = classes[summary.agent_class]
            item = InstanceDtoBuilder.build_or_skip(
                partial(AgentInstanceListItemDTO.from_class_and_summary, class_entity, summary, t, is_online=is_online),
                kind="agent instance",
                key=f"{summary.agent_class}/{summary.agent_id}",
            )
            if item is not None:
                items.append(item)
        return counts, items

    @staticmethod
    def _list_order(summary: AgentInstanceSummary, t: LocaleHandler) -> tuple[str, str, str]:
        name = t.extract(summary.name) or ""
        return summary.agent_class, name.casefold(), summary.agent_id

    @staticmethod
    async def _send_event(
        *,
        nc: NATS,
        external_agent_event_distributor: ExternalAgentEventDistributor,
        user: UserIdentity,
        input_event: BaseEvent,
        agent_class: str,
        agent_id: str,
        thread_id: ObjectId | None = None,
        display_id: ObjectId | None = None,
        subscribe_to_thread: Annotated[
            bool, "Receive all events in thread, not just the ones from the specified agents"
        ] = False,
    ) -> StopEvent | HumanInTheLoopRequestEvent | ExceptionEvent:
        """Sends an event to a specific agent."""
        if thread_id:
            thread = await ThreadEntity.get_thread_by_id(str(thread_id))
        else:
            thread = await ThreadEntity.create_thread(
                "chat",
                users=[User(user_id=user.id)],
                agents=[AgentInstanceRef(agent_class=agent_class, agent_id=agent_id)],
            )

        topic_manager = AgentThreadTopicManager(
            agent_class="*" if subscribe_to_thread else agent_class,
            agent_id="*" if subscribe_to_thread else agent_id,
            thread_id=str(thread.id),
            display_id=display_id or str(ObjectId()),
            run_id="*",
        )
        external_event = ExternalAgentEvent(
            thread_id=topic_manager.thread_id,
            display_id=topic_manager.display_id,
            event=input_event,
        )
        resources: JsonResources = await ChatService.start_json_event_interaction(
            user=user,
            agent_class=agent_class,
            agent_id=agent_id,
            external_event=external_event,
            topic_manager=topic_manager,
            nc=nc,
            external_agent_event_distributor=external_agent_event_distributor,
        )

        await ChatService.wait_for_stop_then_drain(resources)

        return resources.stop_event

    @staticmethod
    @trace_fn
    async def send_agent_input_event(
        *,
        nc: NATS,
        agent_class: str,
        agent_id: str,
        input_event: StartEvent | HumanInTheLoopResponseEvent,
        external_agent_event_distributor: ExternalAgentEventDistributor,
        thread_id: ObjectId | None,
        display_id: ObjectId | None,
        user: UserIdentity,
        subscribe_to_thread: Annotated[
            bool, "Receive all events in thread, not just the ones from the specified agents"
        ] = False,
    ) -> StopEvent | HumanInTheLoopRequestEvent | ExceptionEvent:
        """Sends an event (start or HITL response) to a specific agent and waits for a response."""
        return await AgentService._send_event(
            nc=nc,
            external_agent_event_distributor=external_agent_event_distributor,
            user=user,
            input_event=input_event,
            agent_class=agent_class,
            agent_id=agent_id,
            thread_id=thread_id,
            display_id=display_id,
            subscribe_to_thread=subscribe_to_thread,
        )

    @staticmethod
    @trace_fn
    async def send_agent_input_event_stream(
        *,
        nc: NATS,
        agent_class: str,
        agent_id: str,
        input_event: StartEvent | HumanInTheLoopResponseEvent,
        external_agent_event_distributor: ExternalAgentEventDistributor,
        thread_id: ObjectId | None,
        display_id: ObjectId | None,
        user: UserIdentity,
        subscribe_to_thread: Annotated[
            bool, "Receive all events in thread, not just the ones from the specified agents"
        ] = False,
    ) -> StreamingResources:
        """
        Sends an event (start or HITL response) to a specific agent and returns streaming resources for SSE.
        Yields ALL events (not just chunks) as raw events without conversion.
        """
        if thread_id:
            thread = await ThreadEntity.get_thread_by_id(str(thread_id))
        else:
            thread = await ThreadEntity.create_thread(
                "chat",
                users=[User(user_id=user.id)],
                agents=[AgentInstanceRef(agent_class=agent_class, agent_id=agent_id)],
            )

        topic_manager = AgentThreadTopicManager(
            agent_class="*" if subscribe_to_thread else agent_class,
            agent_id="*" if subscribe_to_thread else agent_id,
            thread_id=str(thread.id),
            display_id=display_id or str(ObjectId()),
            run_id="*",
        )

        external_event = ExternalAgentEvent(
            thread_id=topic_manager.thread_id,
            display_id=topic_manager.display_id,
            event=input_event,
        )
        ChatService.ensure_answered_by_run_user(external_event, user)

        stop_signal = asyncio.Event()
        event_queue: asyncio.Queue[DisplayEvent] = asyncio.Queue()

        resources = StreamingResources(
            stop_signal=stop_signal,
            subscriber=None,
            chunk_queue=event_queue,
            stop_event=None,
        )

        async def event_handler(event: DisplayEvent, topic: AgentInstanceTopic):
            """Handles every event the API token's scope reaches and puts it in the queue without conversion."""
            if not ChatService.event_within_token_scope(topic, user.token_scope):
                return
            logger.debug(f"Received event for streaming: {event.event_name}")

            await event_queue.put(event)

            is_primary_agent = topic.agent_class == agent_class and topic.agent_id == agent_id

            if event.is_stop_event and is_primary_agent:
                logger.debug("Received stop event. Stopping stream")
                resources.stop_event = event
                await subscriber.stop()
                stop_signal.set()
            elif event.is_exception_event:
                logger.warning(f"Received exception event: {event.event_name}")
                resources.stop_event = event
                await subscriber.stop()
                stop_signal.set()
            elif event.is_hitl_request_event:
                logger.debug(f"Received HITL request event: {event.event_name}")
                resources.stop_event = event
                await subscriber.stop()
                stop_signal.set()

        subscriber = AgentNCSubscriber.for_thread_display_events(
            nc=nc,
            topic_manager=topic_manager,
            handler=event_handler,
            subscriber_name="AgentServiceSendAgentInputEventStream",
        )
        resources.subscriber = subscriber
        await subscriber.start()
        logger.debug(f"Subscriber created for streaming subject: {subscriber.subject}")

        await external_agent_event_distributor.distribute_event(
            external_event, user, target_agent=AgentInstanceRef(agent_class=agent_class, agent_id=agent_id)
        )

        return resources

    @staticmethod
    @trace_fn
    async def get_agent_instance_threads(
        *,
        agent_class: str,
        agent_id: str,
        t: LocaleHandler,
        page: int = 1,
        page_size: int = 20,
        user_id: str,
        token_scope: list[str] | None = None,
    ) -> tuple[int, list[ThreadDTO]]:
        """Retrieves a paginated list of the user's threads that a specific agent instance is part of."""
        return await ThreadService.get_paginated_threads_for_agent(
            agent_class,
            agent_id,
            t=t,
            page=page,
            page_size=page_size,
            user_id=user_id,
            token_scope=token_scope,
        )

    @staticmethod
    @trace_fn
    async def get_agent_configuration(agent_class: str, agent_id: str) -> dict[str, Any]:
        """
        Retrieve the current configuration data for a specific agent, encrypted at secret paths.
        Returns empty dict if no configuration has been saved.

        Deliberately not masked: the agent decrypts its secrets only when it validates the config, so the RPC
        reply, and the RunContext the agent stores it in, carry ciphertext and never plaintext.

        `AgentConfigResponder` serves this over NATS RPC, and the requester (`NCRequester`) gives it one 5 s shot
        with no retry. The read is awaited rather than blocking, so it no longer competes with every other
        coroutine in this process for that budget.
        """
        config_entity = await AgentConfigEntityDocument.find_for_class_and_id(agent_class, agent_id)
        if config_entity and config_entity.config_data:
            return config_entity.config_data
        return {}

    @staticmethod
    @trace_fn
    async def update_agent_instance(
        agent_class: str, agent_id: str, configuration: dict[str, Any], t: LocaleHandler, *, user: UserIdentity
    ) -> dict[str, Any]:
        """
        Update the configuration data for a specific agent instance.
        Validates the configuration against the agent's schema before saving, and stores secrets encrypted.
        """
        class_entity = await AgentClassEntity.get_by_agent_class(agent_class)
        if not class_entity:
            raise HTTPException(status_code=404, detail=f"Agent class {agent_class} not found.")

        config_entity = await AgentConfigEntityDocument.find_for_class_and_id(agent_class, agent_id)
        if not config_entity:
            raise HTTPException(status_code=404, detail=f"Agent config {agent_class}/{agent_id} not found.")

        configuration = InstanceConfigHelper.normalize_form_configuration(configuration)
        # Before the required-field check, so a secret left untouched in the form, which comes back as its mask,
        # counts as filled in.
        configuration = ConfigSecrets.restored(configuration, config_entity.config_data, class_entity.form_elements)

        config_model = ModelCreationService.create_config_model(class_entity.agent_config_specs.to_specs())
        # Before the generated model, which only sees the schema's notion of required — a key being
        # present. A starred field submitted as "" or None satisfies that and is caught only here.
        InstanceConfigHelper.reject_blank_required_fields(class_entity.form_elements, configuration)
        config_instance = InstanceConfigHelper.validate_config_for_update(configuration, config_model)
        InstanceConfigHelper.reject_invalid_values(class_entity.form_elements, configuration, t)
        await ModelLimitValidator.reject_values_beyond_model_limits(class_entity.form_elements, configuration, user, t)

        await ConfigAuthorizationService.validate_for_user_or_raise(
            form_elements=class_entity.form,
            config=configuration,
            user=user,
            t=t,
        )

        config_entity = InstanceConfigHelper.apply_metadata_to_document(config_instance, config_entity)

        # Pin agent_id to the immutable instance key: the agent publishes under config_data["agent_id"]
        # while the SSE handler addresses it by the entity key, and a mismatch silently fails the
        # is_primary_agent stop check (stream never closes -> no title/follow-up). Mirrors create.
        configuration["agent_id"] = agent_id
        configuration = ConfigSecrets.encrypted(configuration, class_entity.form_elements)
        config_entity.config_data = configuration
        await config_entity.save_changes()

        return configuration

    @staticmethod
    @trace_fn
    async def get_agent_classes(t: LocaleHandler, online: bool | None = None) -> list[AgentClassDTO]:
        """Returns all agent classes from the database."""
        agent_classes = []
        online_threshold = await AgentClassEntity.online_threshold()
        for class_entity in await AgentClassEntity.get_all():
            is_online = class_entity.is_online_since(online_threshold)
            if online is not None and is_online != online:
                continue
            agent_classes.append(AgentClassDTO.from_entity(class_entity, t, is_online=is_online))
        return agent_classes

    @staticmethod
    @trace_fn
    async def get_agent_class(agent_class: str, t: LocaleHandler) -> AgentClassDTO:
        """Returns a specific agent class from the database."""
        class_entity = await AgentClassEntity.get_by_agent_class(agent_class)
        if class_entity is None:
            raise HTTPException(status_code=404, detail=f"Agent class {agent_class} not found.")
        is_online = class_entity.is_online_since(await AgentClassEntity.online_threshold())
        return AgentClassDTO.from_entity(class_entity, t, is_online=is_online)

    @staticmethod
    @trace_fn
    async def get_agent_class_instances(
        agent_class: str, t: LocaleHandler, access_checker: AccessChecker
    ) -> list[AgentInstanceListItemDTO]:
        """The instances of one class the caller may see, ordered by name and ID, as a list shows them.

        Filters on the lightweight summaries before building anything; a record that fails to build is skipped
        and logged.
        """
        class_entity = await AgentClassEntity.get_by_agent_class(agent_class)
        if class_entity is None:
            raise HTTPException(status_code=404, detail=f"Agent class {agent_class} not found.")

        is_online = class_entity.is_online_since(await AgentClassEntity.online_threshold())
        visible = [
            summary
            for summary in await AgentConfigEntityDocument.find_summaries([agent_class])
            if access_checker.has_access_to_agent(summary.agent_class, summary.agent_id)
        ]
        visible.sort(key=lambda summary: AgentService._list_order(summary, t))
        items = (
            InstanceDtoBuilder.build_or_skip(
                partial(AgentInstanceListItemDTO.from_class_and_summary, class_entity, summary, t, is_online=is_online),
                kind="agent instance",
                key=f"{agent_class}/{summary.agent_id}",
            )
            for summary in visible
        )
        return [item for item in items if item is not None]

    @staticmethod
    @trace_fn
    async def create_agent_instance(
        agent_class: str,
        request: CreateAgentInstanceRequest,
        t: LocaleHandler,
        *,
        user: UserIdentity,
    ) -> FullAgentInstanceDTO:
        """
        Creates a new agent instance from an existing agent class.
        Requires the agent class to be online (i.e., the agent must be running).
        """
        class_entity = await AgentClassEntity.get_by_agent_class(agent_class)
        if class_entity is None:
            raise HTTPException(status_code=404, detail=f"Agent class '{agent_class}' not found.")

        if not class_entity.is_online_since(await AgentClassEntity.online_threshold()):
            raise HTTPException(
                status_code=503,
                detail=f"Agent class '{agent_class}' is not online. Make sure the agent is running.",
            )

        existing_config = await AgentConfigEntityDocument.find_for_class_and_id(agent_class, request.agent_id)
        if existing_config:
            raise HTTPException(
                status_code=409, detail=f"Agent instance '{agent_class}/{request.agent_id}' already exists."
            )

        config, config_instance = await AgentService.validated_instance_config(
            class_entity, request.agent_id, request.configuration, t
        )
        await ModelLimitValidator.reject_values_beyond_model_limits(class_entity.form_elements, config, user, t)

        await ConfigAuthorizationService.validate_for_user_or_raise(
            form_elements=class_entity.form,
            config=config,
            user=user,
            t=t,
        )

        config_entity = await AgentService.insert_instance(class_entity, request.agent_id, config, config_instance)

        if user.acting_within_tenant is not None:
            await AgentService._grant_instance_access(agent_class, request.agent_id, user, config_entity)

        return FullAgentInstanceDTO.from_class_and_config(class_entity, config_entity, t, is_online=True)

    @staticmethod
    @trace_fn
    async def validated_instance_config(
        class_entity: AgentClassEntity, agent_id: str, configuration: dict[str, Any], t: LocaleHandler
    ) -> tuple[dict[str, Any], BaseModel]:
        """A new profile's configuration checked against the class's announced schema and form, as stored, with the
        validated model. Raises a 400 naming what is wrong. Nothing here depends on who creates the profile."""
        config = InstanceConfigHelper.normalize_form_configuration(configuration)
        # Nothing is stored yet, so a mask carried over from a cloned or imported profile is refused with a 400.
        config = ConfigSecrets.restored(config, None, class_entity.form_elements)

        config_model = ModelCreationService.create_config_model(class_entity.agent_config_specs.to_specs())
        # Before the generated model, which only sees the schema's notion of required — a key being
        # present. A starred field submitted as "" or None satisfies that and is caught only here.
        InstanceConfigHelper.reject_blank_required_fields(class_entity.form_elements, config)
        config_instance = InstanceConfigHelper.validate_config_for_create(config, config_model)
        InstanceConfigHelper.reject_invalid_values(class_entity.form_elements, config, t)
        return config, config_instance

    @staticmethod
    @trace_fn
    async def insert_instance(
        class_entity: AgentClassEntity,
        agent_id: str,
        config: dict[str, Any],
        config_instance: BaseModel,
        default_for_tenant_id: str | None = None,
    ) -> AgentConfigEntityDocument:
        """Stores a validated profile with its secrets encrypted. Grants no access: that depends on who creates it."""
        agent_class = class_entity.agent_class
        metadata = InstanceConfigHelper.extract_config_metadata(config_instance, class_entity.icon)
        locale = InstanceConfigHelper.build_locale_entities(
            metadata.name, metadata.description, agent_class, metadata.icon
        )

        full_config_data = ConfigSecrets.encrypted(
            {
                **config,
                "agent_class": agent_class,
                "agent_id": agent_id,
            },
            class_entity.form_elements,
        )

        config_entity = AgentConfigEntityDocument(
            agent_class=agent_class,
            agent_id=agent_id,
            name=locale.name,
            description=locale.description,
            icon=locale.icon,
            config_data=full_config_data,
            default_for_tenant_id=default_for_tenant_id,
        )
        await config_entity.insert()
        return config_entity

    @staticmethod
    @trace_fn
    async def delete_agent_instance(agent_class: str, agent_id: str) -> None:
        """Deletes an agent instance, its schedules in every tenant, and the per-instance access it was granted.

        Profiles belong to no tenant, so the schedules go wherever they were created; their threads and events stay,
        as a deleted profile's always have.
        """
        config = await AgentConfigEntityDocument.find_for_class_and_id(agent_class, agent_id)
        if not config:
            raise HTTPException(status_code=404, detail=f"Agent instance '{agent_class}/{agent_id}' not found.")

        # Schedules first: a failure here leaves the profile with fewer schedules, which is harmless, while the other
        # order could leave schedules aimed at a profile that no longer exists, skipped with a warning every tick.
        await ScheduleEntity.delete_for_profile(agent_class, agent_id)
        await config.delete()

        rules = [
            AccessChecker.agent_instance_user_rule(agent_class, agent_id),
            AccessChecker.agent_instance_admin_rule(agent_class, agent_id),
        ]
        role_name = AgentService._instance_admin_role_name(agent_id)
        AgentService._best_effort(
            lambda: TenantMetadataEntity.revoke_access_rule_from_all_tenants(rules), f"revoke {rules}"
        )
        AgentService._best_effort(
            lambda: RoleEntity.delete_role_from_all_tenants(role_name), f"delete role {role_name}"
        )

    @staticmethod
    def _instance_admin_role_name(agent_id: str) -> str:
        """Per-instance admin role name: the (globally unique) agent id PascalCased, suffixed with 'Admin'.

        Keying on the immutable, unique agent id keeps the name stable and collision-free — e.g.
        'access-test' yields 'AccessTestAdmin'.
        """
        pascal_case = "".join(word[:1].upper() + word[1:] for word in re.split(r"[^0-9A-Za-z]+", agent_id) if word)
        return f"{pascal_case}Admin"

    @staticmethod
    async def _grant_instance_access(
        agent_class: str, agent_id: str, user: UserIdentity, config_entity: AgentConfigEntityDocument
    ) -> None:
        """Grants the creating tenant and creator per-instance admin access, rolling back on failure.

        Tenant ceiling gets the instance rule only when not already covered by a broader rule;
        the creator always receives a dedicated per-instance admin role.
        """
        tenant = user.acting_within_tenant
        role_name = AgentService._instance_admin_role_name(agent_id)
        granted_tenant_rule = False
        created_role = False
        try:
            AccessChecker.require_literal_segments(agent_class, agent_id)
            admin_rule = AccessChecker.agent_instance_admin_rule(agent_class, agent_id)
            if not AccessChecker.rules_grant_admin_to_agent_instance(tenant.access_rules, agent_class, agent_id):
                TenantMetadataEntity.grant_access_rule(tenant.id, admin_rule)
                granted_tenant_rule = True
            created_role = AgentService._ensure_instance_admin_role(
                role_name, admin_rule, tenant.id, agent_class, agent_id
            )
            UserTenantRoleEntity.add_roles(user.id, tenant.id, [role_name])
        except Exception as error:
            if created_role:
                AgentService._best_effort(
                    lambda: RoleEntity.delete_role_from_all_tenants(role_name), f"delete role {role_name}"
                )
            if granted_tenant_rule:
                AgentService._best_effort(
                    lambda: TenantMetadataEntity.revoke_access_rule_from_all_tenants([admin_rule]),
                    f"revoke {admin_rule}",
                )
            try:
                await config_entity.delete()
            except Exception:
                logger.exception("Best-effort step failed: delete config")
            raise HTTPException(
                status_code=500,
                detail=(
                    f"Agent instance '{agent_class}/{agent_id}' was created but access could not be granted; "
                    "the creation was rolled back."
                ),
            ) from error

    @staticmethod
    def _best_effort(action: Callable[[], Any], description: str) -> None:
        """Runs a compensating/cleanup action, swallowing and logging any failure.

        Used for rollback and post-delete cleanup so a secondary failure never masks the
        primary outcome or aborts a delete whose instance is already gone.
        """
        try:
            action()
        except Exception:
            logger.exception("Best-effort step failed: %s", description)

    @staticmethod
    def _ensure_instance_admin_role(
        role_name: str, admin_rule: str, tenant_id: str, agent_class: str, agent_id: str
    ) -> bool:
        """Creates the per-instance admin role if absent. Returns whether it was created."""
        if RoleEntity.objects(name=role_name, tenant_id=tenant_id).first():
            return False
        RoleEntity.create_tenant_role(
            name=role_name,
            description=f"Admin access to agent instance {agent_class}/{agent_id}",
            access_rules=[admin_rule],
            tenant_id=tenant_id,
        )
        return True
