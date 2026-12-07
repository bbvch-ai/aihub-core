import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from mongoengine import connect, disconnect
from swiss_ai_hub.core.distributor import ExternalAgentEventDistributor
from swiss_ai_hub.core.infrastructure import AIHubSettings, MongoSettings, NatsSettings
from swiss_ai_hub.core.persistence import BeanieInitializer
from swiss_ai_hub.core.subscribers import AgentNCSubscriber
from swiss_ai_hub.core.topic_managers import AgentTopicManager

from swiss_ai_hub.bot.persistence.bot_document_models import BotDocumentModels
from swiss_ai_hub.bot.persistence.entities.conversation_entity import ConversationEntity
from swiss_ai_hub.bot.routes.bot_in_the_loop.bot_in_the_loop_handler import BotInTheLoopHandler
from swiss_ai_hub.bot.routes.bot_in_the_loop.bot_in_the_loop_path_seeder import BotInTheLoopPathSeeder
from swiss_ai_hub.bot.routes.bot_in_the_loop.bot_in_the_loop_settings import BotInTheLoopSettings


@asynccontextmanager
async def lifetime_manager(app: FastAPI) -> AsyncGenerator:
    print(AIHubSettings().startup_banner)
    logging.info("Initializing NATS connection and resources")

    # Connect to MongoDB via Cosmos
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
        uuidRepresentation="standard",
    )
    # MongoEngine still serves the persisted agent events the distributor reads; threads, roles and the bot's own
    # conversations and paths are Beanie.
    beanie_client = BeanieInitializer.create_client()
    await BeanieInitializer.initialize(beanie_client, BotDocumentModels.DOCUMENT_MODELS)

    # Configure TTL index after connection is established
    if hasattr(app.state, "conversation_ttl_days"):
        conversation_ttl_days = app.state.conversation_ttl_days
        logging.info(f"Configuring TTL index with {conversation_ttl_days} days")
        await ConversationEntity.update_ttl_index(conversation_ttl_days)

    try:
        # Connect to NATS and setup JetStream
        nc = await NatsSettings.create_client()
        js = nc.jetstream()

        topic_manager = AgentTopicManager()

        # Setup Bot In The Loop subscriber
        bot_in_the_loop_handler = BotInTheLoopHandler()
        await BotInTheLoopPathSeeder.seed(BotInTheLoopSettings(), bot_in_the_loop_handler.path)
        bot_in_the_loop_subscriber = AgentNCSubscriber.for_all_agent_events(
            nc=nc,
            topic_manager=topic_manager,
            handler=bot_in_the_loop_handler.handle_event,
            subscriber_name="BotInTheLoop",
        )
        await bot_in_the_loop_subscriber.start()

        external_agent_event_distributor = ExternalAgentEventDistributor(
            nc=nc, js=js, name="BotExternalAgentEventDistributor"
        )

        # Store resources in app state
        app.state.nc = nc
        app.state.js = js
        app.state.bot_in_the_loop_handler = bot_in_the_loop_handler
        app.state.external_agent_event_distributor = external_agent_event_distributor

        # Yield control back to FastAPI to start serving requests
        yield

        # Shutdown: stop subscribers
        await bot_in_the_loop_subscriber.stop()
        disconnect()
        await beanie_client.close()

    finally:
        # Close NATS connection on exit
        await nc.close()
