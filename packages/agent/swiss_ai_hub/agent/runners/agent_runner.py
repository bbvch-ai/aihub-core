import asyncio
import logging

from mongoengine import connect, disconnect
from mongoengine.connection import get_connection
from nats.aio.client import Client as NATS
from nats.js import JetStreamContext
from pymilvus import MilvusClient
from pymongo import AsyncMongoClient
from redis.asyncio import Redis
from swiss_ai_hub.core.agents import ANONYMISE_CONFIG_KEY, CRON_CONFIG_KEY, AgentConfig
from swiss_ai_hub.core.events import ClassDiscoveryRequestEvent, EventSpecs
from swiss_ai_hub.core.events.agent import (
    AgentClassDiscoveryResponseEvent,
    CronStartEvent,
    UserMessageEvent,
)
from swiss_ai_hub.core.form import ConfigSpecs, FormkitElement
from swiss_ai_hub.core.form.template_data import TemplateData
from swiss_ai_hub.core.infrastructure import AIHubSettings, MilvusSettings, MongoSettings, NatsSettings, RedisSettings
from swiss_ai_hub.core.persistence import BeanieInitializer
from swiss_ai_hub.core.publishers import NCPublisher
from swiss_ai_hub.core.routes import HealthCheckProvider, HealthServer
from swiss_ai_hub.core.routes.health.dto.health_response import AgentHealthChecks
from swiss_ai_hub.core.routes.health.health_checks import check_milvus, check_nats_sync, check_redis_sync
from swiss_ai_hub.core.subscribers import AgentJSSubscriber, AgentNCSubscriber, JSSubscriber, NCSubscriber
from swiss_ai_hub.core.topic_managers import AgentClassTopicManager, AgentTopicManager
from swiss_ai_hub.core.topics.discovery.agent.agent_class_discovery_topic import AgentClassDiscoveryTopic
from swiss_ai_hub.core.workflow import WorkflowVisualizer

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.dispatchers.agent_dispatcher import AgentDispatcher
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

logger = logging.getLogger(__name__)


class AgentRunner(HealthCheckProvider):
    """
    An agent runner is responsible for connecting with external services like NATs, JetStream, and Redis, as well
    as running the agent through an agent dispatcher.
    The runner is also responsible for making the agent discoverable by responding to discovery requests.

    The agent_config parameter should be a form-mode AgentConfig instance (created via as_form()).
    It contains:
    - Configurable fields: FormKit elements that define the form for UI configuration
    - Non-configurable fields: Actual values that are deployment-specific and not user-editable

    The form is automatically extracted from agent_config.to_formkit_form().
    Non-configurable values are merged with incoming StartEvent configs by the dispatcher.

    Class-level metadata (name, description, icon) is extracted from the agent_type class variables.
    """

    def __init__(
        self,
        agent_type: type[Agent],
        agent_config: AgentConfig,
        templates: list[AgentConfig] | None = None,
        locale_paths: list[str] | None = None,
        health_port: int = 8090,
    ):
        if not isinstance(agent_type, type):
            raise ValueError("agent_type must be a class, not an instance or module.")
        if not issubclass(agent_type, Agent):
            raise ValueError("agent_type must be a subclass of Agent.")

        self.agent_type = agent_type
        # Schedulability is derived, never declared — handling CronStartEvent is the whole opt-in, exactly
        # as handling UserMessageEvent is what makes an agent conversational. This is the only place that
        # knows both halves needed to offer a schedule: the config, and the agent's start events.
        self.is_schedulable = any(issubclass(event, CronStartEvent) for event in agent_type.get_start_events())
        self.agent_config = agent_config
        # The config as discovery publishes it, deliberately kept beside `agent_config` rather than over
        # it: the runner must not alter what it was handed. `AgentTestRunner` serves `agent_config` back
        # as the run's actual config, so overwriting a real `CronSchedule` there with the form element
        # would hand an agent its own form to execute against.
        self.published_config = agent_config.for_discovery(is_schedulable=self.is_schedulable)
        for capability in agent_type.installed_capabilities():
            self.published_config = capability.published_config(self.published_config, agent_type)
        self.templates = templates or []
        self.agent_config_type = agent_config.__class__
        agent_type.validate_workflow(self.agent_config_type)

        self.name = agent_type.name
        self.description = agent_type.description
        self.icon = agent_type.icon

        self.form = self._published_form()

        self.running = False
        self._stop_signal = asyncio.Event()
        self._loop_task: asyncio.Task | None = None

        self.agent_class = self.agent_type.__name__
        self.topic_manager = AgentClassTopicManager(agent_class=self.agent_class)

        self.nc: NATS | None = None
        self.js: JetStreamContext | None = None
        self.redis: Redis | None = None
        self.milvus_client: MilvusClient | None = None
        self._beanie_client: AsyncMongoClient | None = None

        self.dispatcher: AgentDispatcher | None = None

        self.discovery_event_subscriber: NCSubscriber[ClassDiscoveryRequestEvent] | None = None
        self.control_event_subscriber: JSSubscriber | None = None
        self.nc_publisher: NCPublisher[AgentClassDiscoveryResponseEvent] | None = None

        self.locale_handler = AgentLocaleHandler(locale_paths=locale_paths)

        self._loop: asyncio.AbstractEventLoop | None = None
        self._health_server = HealthServer(
            provider=self,
            default_port=health_port,
            port_env_var="AGENT_HEALTH_PORT",
        )

    def _published_form(self) -> list[FormkitElement]:
        """The published form, with the platform's controls (anonymisation, schedule) after the blueprint's own.

        `anonymise` and `cron` live on `AgentConfig` and Pydantic orders base fields before subclass ones, so left
        where they fall they would sit between the identity fields and a blueprint's first real setting, above
        `system_prompt`. They are platform-injected rather than part of what the blueprint asks an admin to
        configure, so they go last.
        """
        platform_keys = (ANONYMISE_CONFIG_KEY, CRON_CONFIG_KEY)
        elements = self.published_config.to_formkit_form()
        blueprint_elements = [element for element in elements if element.name not in platform_keys]
        platform_elements = [element for key in platform_keys for element in elements if element.name == key]
        return blueprint_elements + platform_elements

    @property
    def entity_name(self) -> str:
        return self.agent_class

    @property
    def entity_type(self) -> str:
        return "agent"

    def get_readiness_checks(self) -> AgentHealthChecks:
        return AgentHealthChecks(
            running=self.running,
            nats=check_nats_sync(self.nc, self._loop) if self._loop else False,
            redis=check_redis_sync(self.redis, self._loop) if self._loop else False,
            milvus=check_milvus(self.milvus_client),
        )

    async def discovery_handler(self, event: ClassDiscoveryRequestEvent, topic: AgentClassDiscoveryTopic):
        """
        Responds to discovery requests by publishing an AgentDiscoveryResponseEvent that includes the basic
        agent configuration as well as some carefully crafted event specifications.
        """
        if topic.agent_class not in [self.agent_class, "*"]:
            logger.debug(f"Discovery request for {topic.agent_class} does not match this agent.")
            return

        logger.debug(f"Received discovery request for {topic.agent_class}.")
        subject = self.topic_manager.get_agent_class_discovery_subject_response(
            topic.call_id, agent_class=self.agent_class
        )

        start_events = self.agent_type.get_start_events()
        start_event_specs = [EventSpecs.from_event_class(e) for e in start_events]

        stop_events = self.agent_type.get_stop_events()
        stop_event_specs = [EventSpecs.from_event_class(e) for e in stop_events]

        hitl_request_events = self.agent_type.get_hitl_request_events()
        hitl_request_event_specs = [EventSpecs.from_event_class(e) for e in hitl_request_events]

        hitl_response_events = self.agent_type.get_hitl_response_events()
        hitl_response_event_specs = [EventSpecs.from_event_class(e) for e in hitl_response_events]

        network_graph = WorkflowVisualizer(agent=self.agent_type).build()

        agent_config_specs = ConfigSpecs.from_form(self.published_config, self.agent_class)

        templates_data: list[TemplateData] = [t.to_template_data(self.published_config) for t in self.templates]

        agent_discovery_response_event = AgentClassDiscoveryResponseEvent(
            agent_class=self.agent_class,
            name=self.name,
            description=self.description,
            icon=self.icon,
            form=self.form,
            agent_config_specs=agent_config_specs,
            is_conversational=any([issubclass(event, UserMessageEvent) for event in start_events]),
            is_schedulable=self.is_schedulable,
            supported_features=sorted(self.agent_type.supported_features()),
            feature_config_fields=self.agent_type.feature_config_fields(),
            supports_response_schema=self.agent_type.supports_response_schema(),
            start_events=start_event_specs,
            stop_events=stop_event_specs,
            hitl_request_events=hitl_request_event_specs,
            hitl_response_events=hitl_response_event_specs,
            network_graph=network_graph,
            templates=templates_data,
        )
        await self.nc_publisher.publish_event(agent_discovery_response_event, subject)

    async def start(self):
        """
        Connects to all external services and starts the agent dispatcher with connecting it to a JetStream stream.
        """
        if self.running:
            logger.warning("AgentRunner is already running.")
            return

        self.running = True
        self._stop_signal.clear()
        self._loop = asyncio.get_running_loop()

        # Connect to NATs and Redis
        self.nc = await NatsSettings.create_client()
        self.js = self.nc.jetstream(timeout=60, publish_async_max_pending=10_000)
        self.redis = RedisSettings.create_client()

        # Connect to Milvus. Optional on purpose: this client only feeds the readiness report - RAG
        # builds its own connection through MilvusVectorStoreConfig - so letting it raise turned a
        # slow Milvus start into a restart loop across every agent container, the same way it did
        # for the API on staging 2026-09-03.
        milvus_settings = MilvusSettings()
        try:
            self.milvus_client = MilvusClient(uri=milvus_settings.URL, token=milvus_settings.get_token())
        # Broad on purpose: pymilvus re-raises the codes in its own IGNORE_RETRY_CODES as bare
        # grpc.RpcError instead of MilvusException, so naming MilvusException would let an
        # UNAUTHENTICATED from a token mismatch crash-loop the container exactly as before.
        except Exception:
            logger.exception("Milvus unreachable at startup, continuing without a client")

        # Connect to MongoDB (skip if already connected)
        try:
            get_connection()
        except Exception:
            connect(
                db=AIHubSettings().MONGO_MAIN_DB_NAME,
                host=MongoSettings().CONNECTION_STRING.get_secret_value(),
                uuidRepresentation="standard",
            )
        # The ported entities are Beanie (#1634); the sandbox reads OpenWebUI accounts, retrievers read access rules.
        self._beanie_client = BeanieInitializer.create_client()
        await BeanieInitializer.initialize(self._beanie_client)

        self.dispatcher = AgentDispatcher(
            self.agent_type,
            self.agent_config,
            self.nc,
            self.js,
            self.redis,
            self.topic_manager,
            self.locale_handler,
        )
        await self.dispatcher.start()

        # Internal/system agents (discoverable=False) skip discovery, so they never register a user-facing
        # blueprint in the Admin UI. They still subscribe to control events below and run normally.
        if self.agent_type.discoverable:
            self.nc_publisher = NCPublisher(f"{self.agent_class}RunnerDiscoveryResponse", self.nc)
            self.discovery_event_subscriber = AgentNCSubscriber.for_agent_class_discovery_request_events(
                self.nc,
                AgentTopicManager(),
                self.discovery_handler,
                subscriber_name=f"{self.agent_class}RunnerDiscoveryRequest",
            )
            await self.discovery_event_subscriber.start()

        # Subscribe to control events
        self.control_event_subscriber = AgentJSSubscriber.for_agent_class_control_events(
            self.nc,
            self.topic_manager,
            handler=self.dispatcher.handle_event,
            js=self.js,
            queue_group=f"agent_runner_{self.agent_class}",
            subscriber_name=f"{self.agent_class}RunnerControlEvents",
        )
        await self.control_event_subscriber.start()

        logger.debug(f"{self.agent_class} is now running and subscribed to incoming messages.")
        self._loop_task = asyncio.create_task(self._run_loop())

        # Start health check server
        self._health_server.start()

    async def stop(self):
        """
        Stops the agent by setting a stop event, unsubscribing, and closing the NATS connection.
        """
        if not self.running:
            logger.warning("AgentRunner is not running.")
            return

        logger.debug(f"Shutting down {self.agent_class}...")

        # Stop health check server first
        self._health_server.stop()
        self._stop_signal.set()

        if self._loop_task is not None:
            await self._loop_task

        else:
            logger.exception(f"Loop task was not running for {self.agent_class}.")

        self.running = False

        await self.discovery_event_subscriber.stop()
        await self.control_event_subscriber.stop()
        await self.dispatcher.stop()

        if self.nc:
            await self.nc.close()

        if self.redis:
            await self.redis.close()

        if self.milvus_client:
            self.milvus_client.close()

        if self._beanie_client:
            await self._beanie_client.close()

        disconnect()

    async def _run_loop(self):
        """A background task that keeps the runner alive until stopped."""
        try:
            while not self._stop_signal.is_set():
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            if self.nc:
                await self.nc.close()

    async def run_forever(self):
        """
        Starts the agent and waits indefinitely (or until a stop event is triggered).
        Useful for production usage where the agent should run until manually stopped.
        """
        logger.debug(f"Starting {self.agent_class}")
        await self.start()
        try:
            await self._stop_signal.wait()
        except KeyboardInterrupt:
            await self.stop()
