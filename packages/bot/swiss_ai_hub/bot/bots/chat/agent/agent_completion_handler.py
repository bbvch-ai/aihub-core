import asyncio
from collections.abc import AsyncGenerator

from bson import ObjectId
from llama_index.core.base.llms.types import ChatMessage, ContentBlock, ImageBlock, MessageRole, TextBlock
from microsoft_agents.hosting.core import TurnContext
from nats.aio.client import Client as NATS
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.distributor import ExternalAgentEventDistributor
from swiss_ai_hub.core.events.agent import ExceptionEvent
from swiss_ai_hub.core.routes import ChatService, JsonResources, StreamingResources

from swiss_ai_hub.bot.bots.chat.bot_access_denied_error import BotAccessDeniedError
from swiss_ai_hub.bot.bots.chat.bot_reply import BotReply
from swiss_ai_hub.bot.bots.chat.bot_reply_stream import BotReplyStream
from swiss_ai_hub.bot.bots.chat.completion_handler import CompletionHandler
from swiss_ai_hub.bot.persistence.entities.conversation_entity import Content, Message


class AgentCompletionHandler(CompletionHandler):
    """
    Strategy for handling Agent completions.
    """

    @staticmethod
    async def get_completion(
        turn_context: TurnContext,
        path: str,
        agent_class: str,
        agent_id: str,
        nc: NATS,
        external_agent_event_distributor: ExternalAgentEventDistributor,
        thread_id: ObjectId | None = None,
        display_id: ObjectId | None = None,
        locale: str | None = None,
        **kwargs,
    ) -> BotReply:
        """Get a non-streaming Agent completion."""
        resources: JsonResources = await AgentCompletionHandler.chat_completion(
            turn_context=turn_context,
            path=path,
            agent_class=agent_class,
            agent_id=agent_id,
            nc=nc,
            external_agent_event_distributor=external_agent_event_distributor,
            thread_id=thread_id,
            display_id=display_id,
            stream=False,
            locale=locale,
        )

        if isinstance(resources.stop_event, ExceptionEvent):
            raise RuntimeError(resources.stop_event.message)

        await ChatService.wait_for_stop_then_drain(resources)
        await resources.subscriber.stop()

        chat_content = ChatService.build_json_response_content(resources.chunk_events, resources.stop_event)
        return BotReply(text=chat_content.content, notices=resources.notices)

    @staticmethod
    async def get_stream_completion(
        turn_context: TurnContext,
        path: str,
        agent_class: str,
        agent_id: str,
        nc: NATS,
        external_agent_event_distributor: ExternalAgentEventDistributor,
        thread_id: ObjectId | None = None,
        display_id: ObjectId | None = None,
        locale: str | None = None,
        **kwargs,
    ) -> BotReplyStream:
        """Get a streaming Agent completion; its notices are complete once the chunks are exhausted."""
        resources: StreamingResources = await AgentCompletionHandler.chat_completion(
            turn_context=turn_context,
            path=path,
            agent_class=agent_class,
            agent_id=agent_id,
            nc=nc,
            external_agent_event_distributor=external_agent_event_distributor,
            thread_id=thread_id,
            display_id=display_id,
            stream=True,
            locale=locale,
        )

        if isinstance(resources.stop_event, ExceptionEvent):
            raise RuntimeError(resources.stop_event.message)

        return BotReplyStream(chunks=AgentCompletionHandler._answer_chunks(resources), resources=resources)

    @staticmethod
    async def _answer_chunks(resources: StreamingResources) -> AsyncGenerator[str]:
        """Ends after the drain grace, so notices published just before the stop are on the resources by then."""
        while True:
            if resources.stop_signal.is_set() and resources.chunk_queue.empty():
                break
            try:
                chunk_event = await asyncio.wait_for(resources.chunk_queue.get(), timeout=30)
            except TimeoutError as e:
                if resources.stop_signal.is_set():
                    break
                raise e

            yield chunk_event.content
            resources.chunk_queue.task_done()
        await ChatService.wait_for_stop_then_drain(resources)

    @staticmethod
    async def chat_completion(
        turn_context: TurnContext,
        path: str,
        agent_class: str,
        agent_id: str,
        nc: NATS,
        external_agent_event_distributor: ExternalAgentEventDistributor,
        thread_id: ObjectId | None = None,
        display_id: ObjectId | None = None,
        stream: bool = False,
        locale: str | None = None,
    ) -> StreamingResources | JsonResources:
        """
        ### What
        - Fetch persisted messages from the database.
        - Convert the messages to the correct format.
        - Start a chat interaction with the Agent.

        ### Why
        - The messages must be converted to the correct format to send them to the Agent.
        - The context is needed to generate the completion.
        """
        persisted_messages: list[Message] = CompletionHandler.get_messages_by_conversation_id(
            conversation_id=turn_context.activity.conversation.id,
            bot_id=turn_context.activity.recipient.id,
        )
        system_message: Message = CompletionHandler.get_system_message(
            turn_context=turn_context,
            path=path,
        )
        if system_message is not None:
            persisted_messages.insert(0, system_message)
        chat_messages: list[ChatMessage] = [
            AgentCompletionHandler._message_to_chat_message(message) for message in persisted_messages
        ]
        user = await CompletionHandler.resolve_user_identity(turn_context, path)
        if not AccessChecker.from_user(user).has_access_to_agent(agent_class, agent_id):
            raise BotAccessDeniedError(user.id, f"agent {agent_class}/{agent_id}")
        if stream:
            return await ChatService.start_stream_chat_interaction(
                user=user,
                agent_class=agent_class,
                agent_id=agent_id,
                messages=chat_messages,
                nc=nc,
                external_agent_event_distributor=external_agent_event_distributor,
                thread_id=thread_id,
                display_id=display_id,
            )
        else:
            return await ChatService.start_json_chat_interaction(
                user=user,
                agent_class=agent_class,
                agent_id=agent_id,
                messages=chat_messages,
                nc=nc,
                external_agent_event_distributor=external_agent_event_distributor,
                thread_id=thread_id,
                display_id=display_id,
                locale=locale,
            )

    @staticmethod
    def _message_to_chat_message(message: Message) -> ChatMessage:
        """
        ### What
        - Convert a message to a `ChatMessage`.

        ### Why
        - The message must be converted to the correct format to send it to the Agent.
        """
        role: MessageRole
        match message.role:
            case "user":
                role = MessageRole.USER
            case "bot":
                role = MessageRole.ASSISTANT
            case "system":
                role = MessageRole.SYSTEM
            case _:
                raise NotImplementedError(f"Role {message.role} not supported")

        return ChatMessage(
            role=role,
            content=[AgentCompletionHandler._content_to_content_block(content) for content in message.content],
            name=message.name,
        )

    @staticmethod
    def _content_to_content_block(content: Content) -> ContentBlock:
        match content.type:
            case "text":
                return TextBlock(text=content.text, block_type="text")
            case "image_url":
                return ImageBlock(url=content.text, block_type="image")
