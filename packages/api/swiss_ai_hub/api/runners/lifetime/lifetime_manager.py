import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

import boto3
from botocore.config import Config
from fastapi import FastAPI
from mongoengine import connect, disconnect
from pymilvus import MilvusClient
from swiss_ai_hub.core.discovery import DiscoverySettings
from swiss_ai_hub.core.distributor import ExternalAgentEventDistributor, ExternalProcessEventDistributor
from swiss_ai_hub.core.incident import IncidentSettings
from swiss_ai_hub.core.infrastructure import (
    AIHubSettings,
    LangfuseProvisioner,
    LiteLLMProxySettings,
    LiteLLMUserReconciler,
    MilvusSettings,
    MongoSettings,
    NatsSettings,
    OpenWebuiProvisioner,
    RedisSettings,
    S3StorageSettings,
)
from swiss_ai_hub.core.persistence import (
    AccessChangeHook,
    AgentConfigChangeHook,
    BeanieInitializer,
    KnowledgeChangeHook,
)
from swiss_ai_hub.core.scheduling import CronScheduler, SchedulerSettings
from swiss_ai_hub.core.subscribers import AgentNCSubscriber, ProcessNCSubscriber
from swiss_ai_hub.core.topic_managers import AgentTopicManager, ProcessTopicManager

from swiss_ai_hub.api.i18n.api_locale_handler import ApiLocaleHandler
from swiss_ai_hub.api.persistance.events.event_persister import EventPersister
from swiss_ai_hub.api.persistance.threads.thread_title_persister import ThreadTitlePersister
from swiss_ai_hub.api.routes.agent.agent_file_upload_service import AgentFileUploadService
from swiss_ai_hub.api.routes.incident.github_issue_client import GitHubIssueClient
from swiss_ai_hub.api.rpc.agent_config_responder import AgentConfigResponder
from swiss_ai_hub.api.rpc.callable_agents_responder import CallableAgentsResponder
from swiss_ai_hub.api.rpc.process_config_responder import ProcessConfigResponder
from swiss_ai_hub.api.runners.lifetime.initialize_db import (
    add_agent_admin_schedule_rule,
    add_knowledge_root_rule,
    add_process_root_rule,
    adopt_legacy_organization_memories,
    carry_over_bucket_model_columns,
    carry_over_pre_pair_knowledge_collections,
    encrypt_plaintext_agent_secrets,
    finalize_role_setup,
    initialize_knowledge_buckets,
    initialize_startup_tenant,
    lower_llm_request_timeouts,
    move_profile_crons_to_schedules,
    remove_retired_cron_form_elements,
    remove_stale_role_names,
    retarget_legacy_organization_memory_profiles,
    strip_retired_agent_config_keys,
    unset_oversized_input_limits,
    warn_about_renamed_scheduler_settings,
    widen_empty_retriever_namespace_scopes,
)
from swiss_ai_hub.api.services.agent_endpoints_discovery_service import AgentEndpointsDiscoveryService
from swiss_ai_hub.api.services.process_endpoints_discovery_service import ProcessEndpointsDiscoveryService
from swiss_ai_hub.api.sockets.manager.web_socket_manager import WebSocketManager
from swiss_ai_hub.api.sockets.sender.web_socket_sender import WebSocketSender
from swiss_ai_hub.api.util.config_secrets import ConfigSecrets

logger = logging.getLogger(__name__)
_background_tasks: set[asyncio.Task] = set()


async def _provision_non_fatal(name: str, provision: Callable[[], Awaitable[None]]) -> None:
    """Provisioning targets external services; their outage must not stop the API from serving.

    The periodic discovery sync already reconciles OpenWebUI non-fatally, so a startup failure
    here only degrades the model picker until the next cycle instead of crash-looping the pod."""
    try:
        await provision()
    except Exception as exception:
        logger.exception(f"{name} provisioning failed (non-fatal): {exception}")


@asynccontextmanager
async def lifetime_manager(app: FastAPI) -> AsyncGenerator:
    """
    Manages the lifecycle of critical application resources, including NATS connections, JetStream context,
    database connections, and event consumers.

    ### Why Use a Lifetime Manager?
    By leveraging FastAPI's lifespan context, we can:
    - Initialize NATS connections and JetStream before the application starts serving requests.
    - Set up database connections (e.g., MongoEngine with Cosmos).
    - Start subscribers that persist and route events to websockets.
    - Ensure orderly shutdown: stop subscribers and close NATS connections when the app stops.

    ### What Happens Here
    1. **NATS & JetStream Setup:**
       Connects to a NATS server and creates a JetStream context (`js`).
    2. **Database Connection:**
       Connects to MongoDB/Cosmos via `MongoEngine` for event persistence.
    3. **Event Persistence Subscriber:**
       Sets up a `JSSubscriber` that listens to all agent events, using `EventPersister` to store them.
    4. **WebSocket Setup:**
       Initializes a `WebSocketManager`, `WebSocketSender`, and `ExternalAgentEventDistributor`.
       Then subscribes to display events via `NCSubscriber` and sends them to connected websockets.
    5. **App State Initialization:**
       Stores references to these resources (`nc`, `js`, `ws_manager`, `ws_sender`, `external_agent_event_distributor`)
       in `app.state`, making them accessible throughout the app.
    6. **Cleanup on Exit:**
       On shutdown, it stops the subscribers and closes the NATS connection.

    This lifecycle manager ensures that the application has all dependencies ready at startup and cleans up
    gracefully on shutdown, improving reliability and maintainability.

    ### Example
    ```python
    app = FastAPI(lifespan=lifetime_manager)
    ```

    When `app` starts, this manager runs and sets up everything. When `app` stops, it tears down resources.
    """

    print(AIHubSettings().startup_banner)
    logging.info("Initializing NATS connection and resources")

    # Connect to MongoDB via Cosmos
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
        uuidRepresentation="standard",
    )
    # The entities already ported to Beanie (#1634); MongoEngine above keeps serving every other one.
    beanie_client = BeanieInitializer.create_client()
    await BeanieInitializer.initialize(beanie_client)

    # Permanent, not a transitional migration: it must outlive `encrypt_plaintext_agent_secrets`. Every response
    # holding a profile masks its secrets, which needs the key, so without this a missing key surfaces only at
    # runtime, where discovery drops each profile it cannot build and the OpenWebUI sync deletes its model. Runs
    # before the config responder and discovery start, and needs nothing but Mongo.
    # Transitional (#2655): before the first read of stored class forms, which a retired element would make raise.
    await remove_retired_cron_form_elements()
    await ConfigSecrets.ensure_key_for_stored_secrets()

    # Connect to Redis
    redis = RedisSettings.create_client()

    # Milvus is optional at startup. Its /healthz turns healthy long before the proxy accepts
    # register, so `depends_on: service_healthy` does not cover the gap: on staging 2026-09-03 the
    # proxy answered "Milvus Proxy is not ready yet" for over 24 minutes, MilvusClient() raised out
    # of the lifespan, and `restart: always` retried the same unready Milvus 56 times - taking auth,
    # threads and every other route down with it. Degrade instead: /ready reports milvus false and
    # use_milvus reconnects on the next request that needs it.
    milvus_settings = MilvusSettings()
    milvus_client: MilvusClient | None = None
    try:
        milvus_client = MilvusClient(uri=milvus_settings.URL, token=milvus_settings.get_token())
    # Broad on purpose: pymilvus re-raises the codes in its own IGNORE_RETRY_CODES as bare
    # grpc.RpcError instead of MilvusException, so naming MilvusException would let an
    # UNAUTHENTICATED from a token mismatch crash-loop the process exactly as before.
    except Exception:
        logger.exception("Milvus unreachable at startup, continuing without a client")

    # Connect to S3 (SeaweedFS)
    s3_settings = S3StorageSettings()
    s3_client = boto3.client(
        "s3",
        endpoint_url=s3_settings.ENDPOINT,
        aws_access_key_id=s3_settings.ACCESS_KEY,
        aws_secret_access_key=s3_settings.SECRET_KEY.get_secret_value(),
        region_name=s3_settings.REGION,
        config=Config(signature_version="s3v4"),
    )
    # Public client for generating presigned URLs accessible from browsers
    s3_public_client = boto3.client(
        "s3",
        endpoint_url=s3_settings.get_public_endpoint(),
        aws_access_key_id=s3_settings.ACCESS_KEY,
        aws_secret_access_key=s3_settings.SECRET_KEY.get_secret_value(),
        region_name=s3_settings.REGION,
        config=Config(signature_version="s3v4"),
    )

    try:
        # Connect to NATS and setup JetStream
        nc = await NatsSettings.create_client()
        js = nc.jetstream()

        # Persist all events
        persister = EventPersister()

        agent_topic_manager = AgentTopicManager()
        agent_event_persist_subscriber = AgentNCSubscriber.for_all_agent_events(
            nc=nc,
            topic_manager=agent_topic_manager,
            handler=persister.persist_agent_event,
            subscriber_name="AgentEventPersister",
        )
        await agent_event_persist_subscriber.start()

        process_topic_manager = ProcessTopicManager()
        process_event_persist_subscriber = ProcessNCSubscriber.for_all_process_events(
            nc=nc,
            topic_manager=process_topic_manager,
            handler=persister.persist_process_event,
            subscriber_name="ProcessEventPersister",
        )
        await process_event_persist_subscriber.start()

        # Setup WebSocket event flow
        ws_manager = WebSocketManager()
        ws_sender = WebSocketSender(ws_manager=ws_manager, event_persister=persister)
        ws_subscriber = AgentNCSubscriber.for_all_agents_display_events(
            nc=nc, topic_manager=agent_topic_manager, handler=ws_sender.send_event, subscriber_name="WebSockets"
        )
        await ws_subscriber.start()

        # Persist conversation titles onto threads from a subscriber that never tears down mid-run —
        # a per-request aggregator unsubscribes on the run's stop event, so a title emitted concurrently
        # with the answer could be dropped (permanently, since the producer-side once-per-thread flag is
        # set on publish).
        thread_title_subscriber = AgentNCSubscriber.for_all_agents_display_events(
            nc=nc,
            topic_manager=agent_topic_manager,
            handler=ThreadTitlePersister.persist_thread_title,
            subscriber_name="ThreadTitlePersister",
        )
        await thread_title_subscriber.start()

        external_agent_event_distributor = ExternalAgentEventDistributor(
            nc=nc, js=js, name="AgentExternalAgentEventDistributor"
        )
        external_process_event_distributor = ExternalProcessEventDistributor(nc=nc, js=js)

        # Setup RPC responders for config fetching
        agent_config_responder = AgentConfigResponder(nc=nc)
        await agent_config_responder.start()

        callable_agents_responder = CallableAgentsResponder(nc=nc)
        await callable_agents_responder.start()

        process_config_responder = ProcessConfigResponder(nc=nc)
        await process_config_responder.start()

        # Store resources in app state
        app.state.nc = nc
        app.state.js = js
        app.state.redis = redis
        app.state.milvus_client = milvus_client
        app.state.s3_client = s3_client
        app.state.s3_public_client = s3_public_client
        app.state.s3_settings = s3_settings
        agent_file_upload_service = AgentFileUploadService(
            s3_client=s3_client,
            s3_public_client=s3_public_client,
        )
        agent_file_upload_service.ensure_bucket_exists()
        app.state.agent_file_upload_service = agent_file_upload_service
        # Absent unless the deployment configured an incident repository. The client caches its
        # installation token, so it has to outlive a request; the endpoints answer 404 while it is None.
        incident_settings = IncidentSettings()
        app.state.incident_client = GitHubIssueClient(incident_settings) if incident_settings.enabled else None
        app.state.event_persister = persister
        app.state.ws_manager = ws_manager
        app.state.ws_sender = ws_sender
        app.state.external_agent_event_distributor = external_agent_event_distributor
        app.state.external_process_event_distributor = external_process_event_distributor
        app.state.agent_config_responder = agent_config_responder
        app.state.callable_agents_responder = callable_agents_responder
        app.state.process_config_responder = process_config_responder

        api_app = app.state.api_app

        langfuse_provisioner = LangfuseProvisioner()
        openwebui_provisioner = OpenWebuiProvisioner(redis=redis)

        discovery_settings = DiscoverySettings()

        if hasattr(api_app.state, "agent_controller"):
            agent_discovery_service = AgentEndpointsDiscoveryService(
                nc=nc,
                api_app=api_app,
                controller=api_app.state.agent_controller,
                locale_handler=ApiLocaleHandler(),
                redis=redis,
                settings=discovery_settings,
            )
            await agent_discovery_service.start()
            app.state.agent_discovery_service = agent_discovery_service
        else:
            logger.warning("Unable to start AgentEndpointsDiscoveryService due to missing state.agent_controller")

        if hasattr(api_app.state, "process_controller"):
            process_discovery_service = ProcessEndpointsDiscoveryService(
                nc=nc,
                api_app=api_app,
                controller=api_app.state.process_controller,
                locale_handler=ApiLocaleHandler(),
                redis=redis,
                settings=discovery_settings,
            )
            await process_discovery_service.start()
            app.state.process_discovery_service = process_discovery_service
        else:
            logger.warning("Unable to start ProcessEndpointsDiscoveryService due to missing state.process_controller")

        # Before seeding: a default role deleted before deletions revoked it would otherwise be re-created first and
        # reach its former holders again through the names this removes.
        remove_stale_role_names()
        await initialize_startup_tenant()
        add_process_root_rule()
        add_knowledge_root_rule()
        add_agent_admin_schedule_rule()
        await finalize_role_setup(redis)
        await initialize_knowledge_buckets()
        await carry_over_bucket_model_columns()
        await strip_retired_agent_config_keys()
        await widen_empty_retriever_namespace_scopes()
        await carry_over_pre_pair_knowledge_collections()
        await lower_llm_request_timeouts()
        await unset_oversized_input_limits()
        await encrypt_plaintext_agent_secrets()
        await retarget_legacy_organization_memory_profiles()
        await _provision_non_fatal("Legacy organization memory", adopt_legacy_organization_memories)
        # Before the scheduler starts, so its first tick already reads the schedules moved out of the profiles.
        await move_profile_crons_to_schedules()
        warn_about_renamed_scheduler_settings()

        # Singleton background work, kept correct across N API replicas by a Redis leader lease.
        # Lifts into aihub-daemon (#1203) by moving these lines — all scheduler state is in Redis.
        # Started after tenant and role initialisation so a first tick cannot outrun them.
        cron_scheduler = CronScheduler(
            redis=redis,
            external_agent_event_distributor=external_agent_event_distributor,
            settings=SchedulerSettings(),
        )
        cron_scheduler.start()
        app.state.cron_scheduler = cron_scheduler

        # Keycloak tells no one when a user is disabled or removed, so their LiteLLM user and key are compared
        # against it on an interval. A Redis lease keeps it to one run per interval across replicas.
        litellm_user_reconciler = LiteLLMUserReconciler(redis=redis)
        litellm_user_reconciler.start()
        app.state.litellm_user_reconciler = litellm_user_reconciler

        # Provision Langfuse with AI-Hub LLM connections
        await _provision_non_fatal("Langfuse", langfuse_provisioner.provision)

        # Provision OpenWebUI with groups, workspace models, and access grants
        await _provision_non_fatal("OpenWebUI", openwebui_provisioner.provision)

        # Re-sync OpenWebUI when access entities change (active tenant switches notify explicitly)
        AccessChangeHook.connect(openwebui_provisioner)

        # Re-sync OpenWebUI workspace models when agent configs are created/renamed/deleted, so the
        # model picker reflects the change immediately instead of on the next periodic discovery cycle
        AgentConfigChangeHook.connect(openwebui_provisioner)

        # Re-sync the OpenWebUI knowledge entries users reference with `#` when collections change
        KnowledgeChangeHook.connect(openwebui_provisioner)

        # Only now: the default assistants and their rules are saved after a discovery round, and saves made before
        # the hooks above were connected would reach OpenWebUI only on a later sync.
        if hasattr(app.state, "agent_discovery_service"):
            app.state.agent_discovery_service.enable_default_tenant_agents()

        # Yield control back to FastAPI to start serving requests
        yield

        # Shutdown: stop subscribers
        await agent_event_persist_subscriber.stop()
        await process_event_persist_subscriber.stop()
        await ws_subscriber.stop()
        await thread_title_subscriber.stop()

        # Stop RPC responders
        if hasattr(app.state, "agent_config_responder"):
            await app.state.agent_config_responder.stop()
        if hasattr(app.state, "callable_agents_responder"):
            await app.state.callable_agents_responder.stop()
        if hasattr(app.state, "process_config_responder"):
            await app.state.process_config_responder.stop()

        if hasattr(app.state, "cron_scheduler"):
            await app.state.cron_scheduler.stop()

        if hasattr(app.state, "litellm_user_reconciler"):
            await app.state.litellm_user_reconciler.stop()

        # Stop the discovery services
        if hasattr(app.state, "agent_discovery_service"):
            await app.state.agent_discovery_service.stop()

        if hasattr(app.state, "process_discovery_service"):
            await app.state.process_discovery_service.stop()

        await persister.close()
        disconnect()
        await beanie_client.close()

        # Close Redis connection
        await redis.aclose()

        # Close Milvus connection. Read it back off app.state rather than using the local: when the
        # startup connection failed, use_milvus builds the client on the first request that needs
        # one and stores it there, and that is the instance holding the open channel.
        if app.state.milvus_client is not None:
            app.state.milvus_client.close()

        # Close S3 connections
        s3_client.close()
        s3_public_client.close()

        # Close the pooled LiteLLM clients
        await LiteLLMProxySettings.aclose_pooled_clients()

    finally:
        # Close NATS connection on exit
        await nc.close()
