import asyncio
import inspect
import io
import logging
import uuid
from collections.abc import AsyncGenerator, Callable
from datetime import UTC, datetime
from functools import partial
from typing import Annotated, Any, ClassVar, Literal

import httpx
from fastapi import HTTPException, UploadFile
from llama_index.core.base.llms.types import ChatMessage, ImageBlock
from mypy_boto3_s3 import S3Client
from nats.aio.client import Client as NATS
from openai import APIStatusError, AsyncOpenAI, AsyncStream, BadRequestError, HttpxBinaryResponseContent
from openai.types import CompletionUsage, ImagesResponse
from openai.types.audio import Transcription, TranscriptionVerbose
from openai.types.chat import ChatCompletion, ChatCompletionChunk, ChatCompletionMessage
from openai.types.chat.chat_completion import Choice as JsonChoice
from openai.types.chat.chat_completion_chunk import Choice, ChoiceDelta
from opentelemetry.propagate import inject
from pydantic import BaseModel
from pydub import AudioSegment
from starlette.responses import StreamingResponse
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.auth.usage import ResourceType, UsageLimits
from swiss_ai_hub.core.distributor import ExternalAgentEventDistributor
from swiss_ai_hub.core.events import ApiPayloadContext
from swiss_ai_hub.core.events.agent import InlineFile, NoticeEvent, StoredImage
from swiss_ai_hub.core.events.agent.control.exception.exception_event import ExceptionEvent
from swiss_ai_hub.core.events.agent.control.stop.stop_event import StopEvent
from swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_request_event import HumanInTheLoopRequestEvent
from swiss_ai_hub.core.exceptions import ModelGatewayErrorHandler
from swiss_ai_hub.core.generative_ai import LLMCosts
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.infrastructure import LiteLLMProxySettings, LiteLLMService, trace_fn
from swiss_ai_hub.core.persistence import AgentConfigEntityDocument, PersistedAgentEventEntity
from swiss_ai_hub.core.persistence.utils import str_to_object_id
from swiss_ai_hub.core.routes import ChatService, JsonResources, StreamingResources

from swiss_ai_hub.api.audio.audio_chunking_service import AudioChunkingService, TranscriptionChunk
from swiss_ai_hub.api.routes.agent.agent_service import AgentService
from swiss_ai_hub.api.routes.model.model_service import ModelService
from swiss_ai_hub.api.routes.openai.dto.aihub_notice import AihubNotice
from swiss_ai_hub.api.routes.openai.dto.chat_completion_request import (
    ChatCompletionRequest,
    UserUploadedFile,
    openai_message_to_llama_index,
)
from swiss_ai_hub.api.routes.openai.dto.embeddings import Embeddings
from swiss_ai_hub.api.routes.openai.dto.embeddings_response import EmbeddingsResponse
from swiss_ai_hub.api.routes.openai.dto.image_generation_request import ImageGenerationRequest
from swiss_ai_hub.api.routes.openai.dto.model_details import ModelDetails
from swiss_ai_hub.api.routes.openai.dto.model_response import ModelResponse
from swiss_ai_hub.api.routes.openai.dto.text_to_speech_request import TextToSpeechRequest
from swiss_ai_hub.api.routes.openai.openai_error_handler import OpenaiErrorHandler
from swiss_ai_hub.api.routes.openai.openai_structured_request import OpenaiStructuredRequest
from swiss_ai_hub.api.routes.thread.thread_service import ThreadService
from swiss_ai_hub.api.util.access_refusal import AccessRefusal

logger = logging.getLogger(__name__)

AIHUB_NOTICES_FIELD = "aihub_notices"


class OpenaiService:
    """
    A service layer that encapsulates the core operations for generative AI, mirroring OpenAI's API functionality.

    OpenaiService provides the business logic for:
    - Retrieving and detailing available AI models.
    - Generating text embeddings.
    - Handling chat completions, supporting both standard and streaming responses.
    - Creating images based on textual prompts.
    - Converting audio files into text (STT) and text into speech (TTS).

    By abstracting these operations, the service ensures consistency with OpenAI's API semantics,
    allowing the underlying implementation to be used seamlessly by the OpenaiController.
    """

    STREAM_END: ClassVar[str] = "data: [DONE]\n\n"

    @staticmethod
    @trace_fn
    async def get_models() -> ModelResponse:
        """
        Retrieve the list of available chat models.
        Returns a ModelResponse containing details of every configured chat model.
        """
        chat_model_names = await OpenaiService._model_names_by_type("chat")
        models = [ModelDetails(id=model_name) for model_name in chat_model_names]
        return ModelResponse(data=models)

    @staticmethod
    @trace_fn
    async def agent_models(access_checker: AccessChecker, t: LocaleHandler) -> list[ModelDetails]:
        """The online conversational agents the user may call, as the models the chat completions endpoint accepts."""
        agent_instances = await AgentService.get_all_agent_instances(t, online=True)
        return [
            ModelDetails(
                id=f"{agent.agent_class}/{agent.agent_id}",
                agent_class=agent.agent_class,
                agent_id=agent.agent_id,
            )
            for agent in agent_instances
            if agent.is_conversational and access_checker.has_access_to_agent(agent.agent_class, agent.agent_id)
        ]

    @staticmethod
    @trace_fn
    async def get_model(model_name: str) -> ModelDetails:
        """
        Fetch details for a specific chat model by name.
        Scans the chat model configurations and returns the matching model's details.
        """
        model_response = await OpenaiService.get_models()
        models = [model for model in model_response.data if model.id == model_name]
        if len(models) == 0:
            raise HTTPException(status_code=404, detail=f"Model {model_name} not found.")
        return models[0]

    @staticmethod
    @trace_fn
    async def get_model_with_assistants(
        *,
        model_name: str,
        t: LocaleHandler,
    ) -> ModelDetails:
        """
        Fetch details for a specific chat model or ai-hub assistant by name.
        Scans the chat model configurations and returns the matching model's or agent's details.
        """
        try:
            return await OpenaiService.get_model(model_name)
        except HTTPException as model_lookup_error:
            # Only a 404 ("not a known model") should fall through to the agent branch; any other error
            # (e.g. a future 403) must propagate rather than be masked as an assistant lookup.
            if model_lookup_error.status_code != 404:
                raise
        agent_class, agent_id = OpenaiService._agent_of(model_name)
        agent_dto = await AgentService.get_agent_instance(agent_class, agent_id, t)

        if not agent_dto.is_conversational:
            raise HTTPException(status_code=400, detail="Agent is not a conversational agent.")

        return ModelDetails(
            id=f"{agent_dto.agent_class}/{agent_dto.agent_id}",
            agent_class=agent_dto.agent_class,
            agent_id=agent_dto.agent_id,
        )

    @staticmethod
    def _agent_of(model_name: str) -> tuple[str, str]:
        """An agent is addressed as `AgentClass/agent_id`; any other name that is no model is unknown."""
        agent_class, separator, agent_id = model_name.partition("/")
        if (
            not separator
            or not AccessChecker.is_concrete_identifier(agent_class)
            or not AccessChecker.is_concrete_identifier(agent_id)
        ):
            raise HTTPException(status_code=404, detail=f"Model {model_name} not found.")
        return agent_class, agent_id

    @staticmethod
    def _has_model_access(access_checker: AccessChecker, model_name: str) -> bool:
        """Whether the checker grants the ``capability/name`` model. A bare id (no ``/``) forms no valid
        rule, so it is denied rather than raising in the template check. Used to filter model listings."""
        capability, _, name = model_name.partition("/")
        return bool(name) and access_checker.has_access_to_model(capability, name)

    @staticmethod
    async def _assert_model_access(user: UserIdentity, model_name: str, t: LocaleHandler) -> None:
        """Enforces per-model access for a direct model invocation. Lives on the service, not the
        controller, so internal (non-HTTP) callers cannot bypass it."""
        if not OpenaiService._has_model_access(AccessChecker.from_user(user), model_name):
            raise await OpenaiService.model_refused(model_name, t)

    @staticmethod
    async def model_refused(model_name: str, t: LocaleHandler) -> HTTPException:
        """A refusal the chat shows as it is, so it names the model as the picker does and never the user's id."""
        name = await OpenaiService._model_display_name(model_name)
        return AccessRefusal(
            message=t("api.common.access_refused.model"), items=[name], hint=t("api.common.access_refused.hint")
        ).as_http_exception()

    @staticmethod
    async def _model_display_name(model_name: str) -> str:
        """The catalog only lends the refusal a nicer name: an unreachable gateway must not turn the 403 into a 502."""
        bare_name = model_name.partition("/")[2] or model_name
        try:
            catalog = await ModelService.get_catalog()
        except (httpx.HTTPError, APIStatusError) as error:
            logger.warning("Model catalog unavailable, refusal names '%s' by its identifier: %s", model_name, error)
            return bare_name
        listed = next((model for model in catalog if model.model_name == model_name), None)
        return listed.display_name if listed else bare_name

    @staticmethod
    async def assistant_refused(agent_class: str, agent_id: str, t: LocaleHandler) -> HTTPException:
        """A 403 whether or not the assistant exists, so a refusal never tells real assistants from made-up ones."""
        profile = await AgentConfigEntityDocument.find_for_class_and_id(agent_class, agent_id)
        name = (profile.name.in_locale(t.locale) if profile else None) or agent_id
        return AccessRefusal(
            message=t("api.common.access_refused.assistant"), items=[name], hint=t("api.common.access_refused.hint")
        ).as_http_exception()

    @staticmethod
    def _apply_model_identity(
        chat_completion_request: ChatCompletionRequest, model_name: str, t: LocaleHandler
    ) -> None:
        """Names the model to itself, because OpenWebUI keeps one history across a model switch and a model
        asked who it is otherwise answers from the transcript — adopting whichever model spoke earlier, and
        looping on the conflict until it exhausts its output budget. Applies to every plain-model request:
        OpenWebUI reaches this endpoint through its own OpenAI connection, whose payload is indistinguishable
        from an external SDK client's, so there is nothing to gate on. Leads the list because Qwen3.5 rejects
        a system message that follows any user or assistant turn — which is also why a caller's own system
        message is merged into this one instead of being left as a second one. See ADR 2026_08_14."""
        identity = t("lib.prompt.model.identity_system_message").format(model_name=model_name.rpartition("/")[2])
        messages = list(chat_completion_request.messages or [])
        leading_message = next(iter(messages), None)

        if leading_message is not None and leading_message.get("role") == "system":
            merged_system_message = OpenaiService._prefixed_system_message(leading_message, identity)
            chat_completion_request.messages = [merged_system_message, *messages[1:]]
        else:
            chat_completion_request.messages = [{"role": "system", "content": identity}, *messages]

    @staticmethod
    def _prefixed_system_message(system_message: dict[str, Any], identity: str) -> dict[str, Any]:
        """Puts the identity ahead of the caller's own system prompt inside a single system message, so the
        caller still wins on task behaviour without the payload carrying a second system message. Qwen3.5 on
        Infomaniak rejects the latter with `400 - System message must be at the beginning`, which reaches the
        user as an empty response — see ADR 2026_06_29."""
        content = system_message.get("content")
        if isinstance(content, str):
            merged: Any = f"{identity}\n\n{content}" if content else identity
        else:
            merged = [{"type": "text", "text": identity}, *(content or [])]
        return {**system_message, "content": merged}

    @staticmethod
    @trace_fn
    async def get_embeddings(
        *,
        model_name: str,
        input_text: str | list[str],
        user: UserIdentity,
        t: LocaleHandler,
        dimensions: int | None = None,
        encoding_format: Literal["float", "base64"] | None = None,
    ) -> EmbeddingsResponse:
        """
        Generate text embeddings using the specified embedding model.
        Identifies the model, prepares parameters, and returns embeddings for the input text.
        """
        await OpenaiService._assert_model_access(user, model_name, t)

        embedding_model_names = await OpenaiService._model_names_by_type("embedding", model_name)

        if len(embedding_model_names) == 0:
            raise HTTPException(status_code=404, detail=f"Model {model_name} not found.")

        client: AsyncOpenAI = await LiteLLMService.openai_aclient_for_user(user)

        embeddings = await client.embeddings.create(
            input=input_text,
            model=model_name,
            dimensions=dimensions,
            encoding_format=encoding_format,
            user=user.id,
        )
        return EmbeddingsResponse(
            model=model_name,
            data=[Embeddings(index=embedding.index, embedding=embedding.embedding) for embedding in embeddings.data],
            usage=embeddings.usage,
        )

    @staticmethod
    @trace_fn
    async def chat_completion(
        *,
        model_name: str,
        chat_completion_request: ChatCompletionRequest,
        user: UserIdentity,
        t: LocaleHandler,
    ) -> ChatCompletion | StreamingResponse:
        """
        Execute a chat completion request with an LLM.
        Delegates to the underlying chat model; supports both synchronous and streaming responses.
        """
        await OpenaiService.get_model(model_name)  # Ensures model exists
        await OpenaiService._assert_model_access(user, model_name, t)
        # Must stay after get_model: its 404 is what routes an assistant to chat_completion_with_assistants'
        # agent branch, and agents own their identity (ADR 2026_06_04). Injecting before it would hand every
        # agent a contradicting persona.
        OpenaiService._apply_model_identity(chat_completion_request, model_name, t)
        max_output_tokens = await OpenaiService._max_output_tokens(model_name)
        caller_limits_output = bool(OpenaiService._caller_output_limits(chat_completion_request))
        OpenaiService._apply_output_limit(chat_completion_request, max_output_tokens)
        explain_blank_answer = not caller_limits_output and OpenaiService._expects_prose(chat_completion_request)
        client: AsyncOpenAI = await LiteLLMService.openai_aclient_for_user(user)

        thread_id, display_id = OpenaiService._extract_thread_and_display_id(chat_completion_request)
        kwargs = OpenaiService._filter_kwargs(
            client.chat.completions.create,
            chat_completion_request,
            user=user,
            locale=t.locale,
            thread_id=thread_id,
            display_id=display_id,
        )
        # A stream is opened here rather than inside the generator so that an upstream rejection (unknown
        # model, exhausted quota) is still raised in the endpoint's scope, where ModelGatewayErrorHandler can
        # turn it into a response that names the cause. Once StreamingResponse has begun, the caller can only
        # observe a truncated stream.
        response = await OpenaiService._create_completion(
            client, kwargs, retry_without_limit=not caller_limits_output and max_output_tokens is not None
        )

        if chat_completion_request.stream:
            return StreamingResponse(
                OpenaiService._relay_chat_stream(response, explain_blank_answer, t),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache, no-store, must-revalidate, no-transform",
                    "X-Accel-Buffering": "no",
                    "Connection": "keep-alive",
                    "Content-Encoding": "identity",
                },
            )
        if explain_blank_answer:
            OpenaiService._explain_empty_answer(response, t)
        return response

    @staticmethod
    async def _max_output_tokens(model_name: str) -> int | None:
        """The model's own output ceiling from LiteLLM, the same number agents request; None when it declares
        none, which a model added through LiteLLM's UI may do."""
        models = await LiteLLMProxySettings().httpx_aclient.get("/v1/model/info")
        model_info = next(
            (model["model_info"] for model in models.json()["data"] if model["model_name"] == model_name), {}
        )
        return model_info.get("max_output_tokens")

    @staticmethod
    def _caller_output_limits(chat_completion_request: ChatCompletionRequest) -> list[str]:
        return [
            field
            for field in ("max_tokens", "max_completion_tokens")
            if getattr(chat_completion_request, field) is not None
        ]

    @staticmethod
    def _apply_output_limit(chat_completion_request: ChatCompletionRequest, max_output_tokens: int | None) -> None:
        """Defaults and caps a plain-model call at the model's output ceiling, because without one a reasoning model
        thinks until the provider's window is full and may answer nothing (aihub-incidents#72)."""
        if max_output_tokens is None:
            return
        requested_fields = OpenaiService._caller_output_limits(chat_completion_request)
        if not requested_fields:
            chat_completion_request.max_tokens = max_output_tokens
        for field in requested_fields:
            setattr(chat_completion_request, field, min(getattr(chat_completion_request, field), max_output_tokens))

    @staticmethod
    def _expects_prose(chat_completion_request: ChatCompletionRequest) -> bool:
        """A caller asking for JSON or a tool call would read an explanation in the answer as a malformed reply."""
        request = chat_completion_request
        asks_for_structure = (request.response_format or {}).get("type", "text") != "text"
        return not (asks_for_structure or request.tools or request.functions)

    @staticmethod
    async def _create_completion(
        client: AsyncOpenAI, kwargs: dict[str, Any], *, retry_without_limit: bool
    ) -> ChatCompletion | AsyncStream[ChatCompletionChunk]:
        """Retries once without the default limit when the provider rejects it for the window. Input and output
        share one window, so a long chat leaves less room than the limit; sending none lets the provider use what
        is left, as it did before the limit existed."""
        try:
            return await client.chat.completions.create(**kwargs)
        except BadRequestError as rejection:
            if not (retry_without_limit and OpenaiService._exceeds_context_window(rejection)):
                raise
        uncapped_kwargs = {key: value for key, value in kwargs.items() if key != "max_tokens"}
        return await client.chat.completions.create(**uncapped_kwargs)

    @staticmethod
    def _exceeds_context_window(rejection: BadRequestError) -> bool:
        """vLLM names the window ("maximum context length"); LiteLLM maps it to ContextWindowExceededError."""
        message = str(rejection).lower()
        return "maximum context length" in message or "contextwindowexceeded" in message

    @staticmethod
    async def _relay_chat_stream(
        response: AsyncStream[ChatCompletionChunk], explain_blank_answer: bool, t: LocaleHandler
    ) -> AsyncGenerator[str]:
        """``async with`` so the upstream stream is closed when the consumer stops early.

        A browser tab closed mid-answer makes Starlette call ``aclose()`` on this generator,
        which raises ``GeneratorExit`` at the ``yield`` — without the context manager nothing
        releases the httpx connection, and ``with_options()`` hands every user a copy over
        one shared pool, so the leaks accumulate against everyone.

        It does not cover a generator that is never started at all: ``aclose()`` on one runs
        no code, so no ``__aexit__`` fires. A ``BackgroundTask`` would not close that gap
        either — Starlette 1.1.0 raises ``ClientDisconnect`` out of ``stream_response`` on
        ASGI spec >= 2.4 and never reaches its ``background`` call.
        """
        last_chunk: ChatCompletionChunk | None = None
        answered_choices: set[int] = set()
        finish_reasons: dict[int, str] = {}
        async with response:
            async for chunk in response:
                last_chunk = chunk
                for choice in chunk.choices:
                    if choice.delta.content or choice.delta.tool_calls:
                        answered_choices.add(choice.index)
                    if choice.finish_reason:
                        finish_reasons[choice.index] = choice.finish_reason
                yield f"data: {chunk.model_dump_json()}\n\n"
                await asyncio.sleep(0)
        if explain_blank_answer and last_chunk is not None:
            for index in OpenaiService._blank_choices(finish_reasons, answered_choices):
                yield f"data: {OpenaiService._empty_answer_chunk(last_chunk, index, t).model_dump_json()}\n\n"
        yield OpenaiService.STREAM_END

    @staticmethod
    def _blank_choices(finish_reasons: dict[int, str], answered_choices: set[int]) -> list[int]:
        """The choices the output limit stopped before they produced anything, each needing its own notice."""
        return sorted(
            index for index, reason in finish_reasons.items() if reason == "length" and index not in answered_choices
        )

    @staticmethod
    def _empty_answer_chunk(last_chunk: ChatCompletionChunk, index: int, t: LocaleHandler) -> ChatCompletionChunk:
        """A closing chunk that says why the answer is blank, since a stream ending on `length` with no content
        reaches the user as an empty reply and nothing else."""
        return ChatCompletionChunk(
            id=last_chunk.id,
            object="chat.completion.chunk",
            created=last_chunk.created,
            model=last_chunk.model,
            choices=[
                Choice(
                    index=index,
                    delta=ChoiceDelta(content=t("api.common.output_budget_exhausted")),
                    finish_reason="length",
                )
            ],
        )

    @staticmethod
    def _explain_empty_answer(completion: ChatCompletion, t: LocaleHandler) -> None:
        """The non-streamed counterpart of `_empty_answer_chunk`: fills the blank answer with the reason."""
        for choice in completion.choices:
            if choice.finish_reason == "length" and not choice.message.content and not choice.message.tool_calls:
                choice.message.content = t("api.common.output_budget_exhausted")

    @staticmethod
    @trace_fn
    async def chat_completion_with_assistants(
        *,
        model_name: str,
        chat_completion_request: ChatCompletionRequest,
        user: UserIdentity,
        nc: NATS,
        usage_limits: UsageLimits,
        external_agent_event_distributor: ExternalAgentEventDistributor,
        t: LocaleHandler,
        s3_client: S3Client,
        aihub_headers: dict[str, str] | None = None,
    ) -> ChatCompletion | StreamingResponse:
        """
        Execute a chat completion request with an LLM or an assistant.
        Delegates to the underlying chat model; supports both synchronous and streaming responses.
        """
        try:
            return await OpenaiService.chat_completion(
                model_name=model_name,
                chat_completion_request=chat_completion_request,
                user=user,
                t=t,
            )
        except HTTPException as e:
            if e.status_code != 404:
                raise

        agent_class, agent_id = OpenaiService._agent_of(model_name)
        if not AccessChecker.from_user(user).has_access_to_agent(agent_class, agent_id):
            raise await OpenaiService.assistant_refused(agent_class, agent_id, t)

        agent_dto = await AgentService.get_agent_instance(agent_class, agent_id, t)

        if not agent_dto.is_conversational:
            raise HTTPException(status_code=400, detail="Agent is not a conversational agent.")

        structured = OpenaiStructuredRequest.from_request(chat_completion_request)
        if structured is not None and not agent_dto.supports_response_schema:
            raise structured.unsupported_by(model_name)

        if chat_completion_request.stream:
            return await OpenaiService.stream_assistant(
                s3_client=s3_client,
                agent_class=agent_class,
                agent_id=agent_id,
                chat_completion_request=chat_completion_request,
                user=user,
                nc=nc,
                usage_limits=usage_limits,
                external_agent_event_distributor=external_agent_event_distributor,
                locale=t.locale,
                aihub_headers=aihub_headers,
                structured=structured,
            )

        return await OpenaiService.json_assistant(
            s3_client=s3_client,
            agent_class=agent_class,
            agent_id=agent_id,
            chat_completion_request=chat_completion_request,
            user=user,
            nc=nc,
            usage_limits=usage_limits,
            external_agent_event_distributor=external_agent_event_distributor,
            locale=t.locale,
            aihub_headers=aihub_headers,
            structured=structured,
        )

    @staticmethod
    @trace_fn
    async def json_assistant(
        *,
        agent_class: str,
        agent_id: str,
        chat_completion_request: ChatCompletionRequest,
        user: UserIdentity,
        nc: NATS,
        usage_limits: UsageLimits,
        external_agent_event_distributor: ExternalAgentEventDistributor,
        s3_client: S3Client,
        locale: str | None = None,
        aihub_headers: dict[str, str] | None = None,
        structured: OpenaiStructuredRequest | None = None,
    ):
        thread_id, display_id = OpenaiService._extract_thread_and_display_id(chat_completion_request)
        requested_features = chat_completion_request.metadata.features if chat_completion_request.metadata else []

        await usage_limits.check_and_raise(user, ResourceType.AGENT, agent_class, agent_id, locale=locale)
        messages, files = await OpenaiService._agent_turn(
            chat_completion_request,
            ApiPayloadContext(
                user=user,
                locale=locale or LocaleHandler.DEFAULT_LOCALE,
                agent_class=agent_class,
                agent_id=agent_id,
                thread_id=thread_id,
                s3_client=s3_client,
            ),
        )

        resources: JsonResources = await ChatService.start_json_chat_interaction(
            user=user,
            agent_class=agent_class,
            agent_id=agent_id,
            messages=messages,
            nc=nc,
            external_agent_event_distributor=external_agent_event_distributor,
            thread_id=str_to_object_id(thread_id),
            display_id=str_to_object_id(display_id),
            files=files,
            requested_features=requested_features,
            response_schema=structured.response_schema if structured else None,
            locale=locale,
            aihub_headers=aihub_headers,
        )
        # Wait until all events are processed, draining trailing events before teardown
        await ChatService.wait_for_stop_then_drain(resources)

        if resources.stop_event.is_exception_event:
            raise HTTPException(resources.stop_event.http_status_code, resources.stop_event.message)

        if structured is not None:
            message, finish_reason = structured.message(resources.stop_event)
        else:
            chat_content = ChatService.build_json_response_content(resources.chunk_events, resources.stop_event)
            message, finish_reason = ChatCompletionMessage(role="assistant", content=chat_content.content), "stop"
        return ChatCompletion(
            id=str(uuid.uuid4()),
            object="chat.completion",
            created=int(datetime.now(UTC).timestamp()),
            model=f"{agent_class}/{agent_id}",
            choices=[JsonChoice(index=0, message=message, finish_reason=finish_reason)],
            usage=OpenaiService._usage(resources.costs),
            **OpenaiService._notices_of(resources.notices),
        )

    @staticmethod
    @trace_fn
    async def stream_assistant(
        *,
        agent_class: str,
        agent_id: str,
        chat_completion_request: ChatCompletionRequest,
        user: UserIdentity,
        nc: NATS,
        usage_limits: UsageLimits,
        external_agent_event_distributor: ExternalAgentEventDistributor,
        s3_client: S3Client,
        locale: str | None = None,
        aihub_headers: dict[str, str] | None = None,
        structured: OpenaiStructuredRequest | None = None,
    ):
        thread_id, display_id = OpenaiService._extract_thread_and_display_id(chat_completion_request)
        requested_features = chat_completion_request.metadata.features if chat_completion_request.metadata else []

        await usage_limits.check_and_raise(user, ResourceType.AGENT, agent_class, agent_id, locale=locale)
        messages, files = await OpenaiService._agent_turn(
            chat_completion_request,
            ApiPayloadContext(
                user=user,
                locale=locale or LocaleHandler.DEFAULT_LOCALE,
                agent_class=agent_class,
                agent_id=agent_id,
                thread_id=thread_id,
                s3_client=s3_client,
            ),
        )

        resources: StreamingResources = await ChatService.start_stream_chat_interaction(
            user=user,
            agent_class=agent_class,
            agent_id=agent_id,
            messages=messages,
            nc=nc,
            external_agent_event_distributor=external_agent_event_distributor,
            thread_id=str_to_object_id(thread_id),
            display_id=str_to_object_id(display_id),
            files=files,
            requested_features=requested_features,
            response_schema=structured.response_schema if structured else None,
            locale=locale,
            aihub_headers=aihub_headers,
        )

        return StreamingResponse(
            OpenaiService._sse_event_generator(
                resources,
                model=f"{agent_class}/{agent_id}",
                include_usage=bool((chat_completion_request.stream_options or {}).get("include_usage")),
                structured=structured,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate, no-transform",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
                "Content-Encoding": "identity",
            },
        )

    @staticmethod
    async def _sse_event_generator(
        resources: StreamingResources,
        model: str,
        include_usage: bool = False,
        structured: OpenaiStructuredRequest | None = None,
    ) -> AsyncGenerator[str]:
        """Every chunk of the answer carries the same id, creation time and model, the role only the first, and the
        stream ends with `[DONE]`, as OpenAI streams it. An agent that fails ends the stream with an error event, which
        the OpenAI SDKs raise as an error instead of showing it as part of the answer.

        A structured answer is sent whole once the agent validated it: what it streamed may be an attempt it then
        corrected."""
        chunk = partial(
            OpenaiService._build_chunk_sse,
            completion_id=f"chatcmpl-{uuid.uuid4().hex}",
            created=int(datetime.now(UTC).timestamp()),
            model=model,
        )
        if structured is not None:
            async for chunk_line in OpenaiService._structured_sse(resources, structured, chunk, include_usage):
                yield chunk_line
            return
        role: Literal["assistant"] | None = "assistant"
        streamed_parts: list[str] = []
        downloads: list[str] = []
        async for chunk_event in ChatService.iter_streamed_display_events(resources):
            if ChatService.is_table_download(chunk_event):
                downloads.append(chunk_event.content)
                continue
            streamed_parts.append(chunk_event.content)
            yield chunk(content=chunk_event.content, role=role)
            role = None

        if resources.stop_event is not None and resources.stop_event.is_exception_event:
            yield OpenaiService._error_sse(resources.stop_event)
            yield OpenaiService.STREAM_END
            return
        # Download links end the answer, also after the part of it an agent did not stream.
        final = OpenaiService._resolve_final_content(
            resources.stop_event, streamed=ChatService.answer_text(streamed_parts)
        )
        yield chunk(
            content=final + "".join(downloads),
            role=role,
            finish_reason="stop",
            extra=OpenaiService._notices_of(resources.notices),
        )
        if include_usage:
            yield chunk(content=None, role=None, usage=OpenaiService._usage(resources.costs))
        yield OpenaiService.STREAM_END

    @staticmethod
    async def _structured_sse(
        resources: StreamingResources,
        structured: OpenaiStructuredRequest,
        chunk: Callable[..., str],
        include_usage: bool,
    ) -> AsyncGenerator[str]:
        async for _ in ChatService.iter_streamed_display_events(resources):
            pass
        if resources.stop_event is not None and resources.stop_event.is_exception_event:
            yield OpenaiService._error_sse(resources.stop_event)
            yield OpenaiService.STREAM_END
            return
        delta, finish_reason = structured.delta(resources.stop_event)
        yield chunk(content=None, role=None, delta=delta)
        yield chunk(
            content=None, role=None, finish_reason=finish_reason, extra=OpenaiService._notices_of(resources.notices)
        )
        if include_usage:
            yield chunk(content=None, role=None, usage=OpenaiService._usage(resources.costs))
        yield OpenaiService.STREAM_END

    @staticmethod
    def _notices_of(notices: list[NoticeEvent]) -> dict[str, list[dict]]:
        """The run's notices as the `aihub_notices` extension field, absent when there are none so a response
        without notices is exactly OpenAI's."""
        return {AIHUB_NOTICES_FIELD: AihubNotice.all_of(notices)} if notices else {}

    @staticmethod
    def _error_sse(exception_event: ExceptionEvent) -> str:
        error = OpenaiErrorHandler.response(exception_event.http_status_code, exception_event.message).body
        return f"data: {error.decode()}\n\n"

    @staticmethod
    def _usage(costs: LLMCosts) -> CompletionUsage:
        return CompletionUsage(
            prompt_tokens=costs.prompt_token_count,
            completion_tokens=costs.completion_token_count,
            total_tokens=costs.prompt_token_count + costs.completion_token_count,
        )

    @staticmethod
    def _resolve_final_content(
        stop_event: StopEvent | HumanInTheLoopRequestEvent | ExceptionEvent | None,
        streamed: str = "",
    ) -> str:
        if stop_event.is_hitl_request_event:
            return stop_event.question
        full_answer = ChatService.terminal_output_text(getattr(stop_event, "output_messages", None))
        return ChatService.missing_suffix(streamed, full_answer)

    @staticmethod
    def _build_chunk_sse(
        *,
        content: str | None,
        completion_id: str,
        created: int,
        model: str,
        role: Literal["assistant"] | None,
        finish_reason: Literal["stop", "tool_calls"] | None = None,
        usage: CompletionUsage | None = None,
        delta: ChoiceDelta | None = None,
        extra: dict[str, Any] | None = None,
    ) -> str:
        """A chunk carrying usage has no choices, the final chunk OpenAI sends when `include_usage` is set. `extra`
        holds the platform's own fields, such as `aihub_notices`, which OpenAI clients ignore."""
        delta = delta or ChoiceDelta(content=content, role=role)
        choices = [] if usage is not None else [Choice(index=0, delta=delta, finish_reason=finish_reason)]
        chunk = ChatCompletionChunk(
            id=completion_id,
            object="chat.completion.chunk",
            created=created,
            model=model,
            choices=choices,
            usage=usage,
            **(extra or {}),
        )
        return f"data: {chunk.model_dump_json()}\n\n"

    @staticmethod
    @trace_fn
    async def generate_image(
        *,
        model_name: str,
        image_generation_request: ImageGenerationRequest,
        user: UserIdentity,
        t: LocaleHandler,
    ) -> ImagesResponse:
        """
        Generate an image using the specified image model.
        Routes the generation request to the corresponding Azure image model client.
        """
        await OpenaiService._assert_model_access(user, model_name, t)

        image_model_names = await OpenaiService._model_names_by_type("image_generation", model_name)
        if len(image_model_names) == 0:
            raise HTTPException(status_code=404, detail=f"Model {model_name} not found.")

        client: AsyncOpenAI = await LiteLLMService.openai_aclient_for_user(user)
        kwargs = OpenaiService._filter_kwargs(client.images.generate, image_generation_request, user=user)
        return await client.images.generate(**kwargs)

    @staticmethod
    @trace_fn
    async def stt(
        *,
        model_name: str,
        file: UploadFile,
        user: UserIdentity,
        t: LocaleHandler,
        language: str | None,
        prompt: str | None,
        response_format: str | None,
        temperature: float | None,
        timestamp_granularities: list[Literal["word", "segment"]] | None,
    ) -> Transcription | TranscriptionVerbose | str:
        """
        Transcribe an audio file to text.
        Utilizes the specified speech-to-text model and parameters to convert audio into transcription.
        Handles chunking of large audio files to comply with API size limits.
        """
        await OpenaiService._assert_model_access(user, model_name, t)

        stt_model_names = await OpenaiService._model_names_by_type("audio_transcription", model_name)
        if len(stt_model_names) == 0:
            raise HTTPException(status_code=404, detail=f"Model {model_name} not found.")

        client: AsyncOpenAI = await LiteLLMService.openai_aclient_for_user(user)

        file_ext = file.filename.rsplit(".", 1)[-1].lower()
        audio = AudioSegment.from_file(file.file, format=file_ext)

        if not AudioChunkingService.contains_speech(audio):
            return OpenaiService._transcription_response(
                text="", audio=audio, language=language, response_format=response_format
            )

        audio_chunks: list[AudioSegment] = await AudioChunkingService.chunk_audio(audio)
        transcription_chunks: list[TranscriptionChunk] = []
        speechless_duration: Annotated[int, "ms"] = 0

        for i, audio_chunk in enumerate(audio_chunks):
            try:
                transcription_chunks.append(
                    await OpenaiService._transcribe_chunk(
                        client=client,
                        model_name=model_name,
                        audio_chunk=audio_chunk,
                        filename=file.filename,
                        index=i,
                        language=language,
                        prompt=prompt,
                        response_format=response_format,
                        temperature=temperature,
                        timestamp_granularities=timestamp_granularities,
                    )
                )
            except APIStatusError as gateway_failure:
                if not ModelGatewayErrorHandler.is_untranscribable_audio(gateway_failure):
                    raise

                speechless_duration += len(audio_chunk)
                # The provider's own wording is kept verbatim here, unlike in the response: it
                # carries the upstream request id, which is the only handle for asking the provider
                # about a chunk it rejected. `str(exception)` would not do — the SDK puts the body
                # there only when it built the exception itself, so the id has to be unwrapped.
                logger.exception(
                    f"Chunk {i + 1}/{len(audio_chunks)} ({len(audio_chunk)} ms) of {file.filename} produced no "
                    f"transcript: {ModelGatewayErrorHandler.upstream_message(gateway_failure)}"
                )

        if speechless_duration:
            logger.error(
                f"{speechless_duration} ms of the {len(audio)} ms in {file.filename} is not in the transcript: the "
                "speech-to-text provider found no speech it could align there."
            )

        # Verified against the provider on 2026-09-04: it answers silence, a pure tone and white
        # noise with this failure, and 1.3 s of speech with a transcript — so the failure is its
        # verdict "no speech here", not a fault. That is the verdict `contains_speech` reaches
        # locally for silence, and it is answered the same way: the empty transcript OpenAI's own
        # API returns for a recording nobody spoke into.
        merged_text: str = (
            AudioChunkingService.merge_transcriptions(transcription_chunks) if transcription_chunks else ""
        )

        return OpenaiService._transcription_response(
            text=merged_text, audio=audio, language=language, response_format=response_format
        )

    @staticmethod
    async def _transcribe_chunk(
        *,
        client: AsyncOpenAI,
        model_name: str,
        audio_chunk: AudioSegment,
        filename: str,
        index: int,
        language: str | None,
        prompt: str | None,
        response_format: str | None,
        temperature: float | None,
        timestamp_granularities: list[Literal["word", "segment"]] | None,
    ) -> TranscriptionChunk:
        buffer = io.BytesIO()
        audio_chunk.export(buffer, format="wav")
        filename_without_ext = filename.rsplit(".", 1)[0] if "." in filename else filename
        file_tuple = (f"{filename_without_ext}_chunk{index}.wav", buffer, "audio/wav")

        return await client.audio.transcriptions.create(
            model=model_name,
            file=file_tuple,
            language=language,
            prompt=prompt,
            response_format=response_format,
            temperature=temperature,
            timestamp_granularities=timestamp_granularities if response_format == "verbose_json" else None,
        )

    @staticmethod
    def _transcription_response(
        *, text: str, audio: AudioSegment, language: str | None, response_format: str | None
    ) -> Transcription | TranscriptionVerbose | str:
        """Chunking merges every chunk into one text, so the formats that carry per-segment timing
        cannot be reassembled and degrade to plain text."""
        if response_format == "text":
            return text
        elif response_format == "srt" or response_format == "vtt":
            logger.warning(f"Format {response_format} not fully supported with chunking, returning as text")
            return text
        elif response_format == "verbose_json":
            return TranscriptionVerbose(
                text=text,
                # The gateway reports no detected language, and the field is required, so an
                # unrequested language has nothing to report but the empty string.
                language=language or "",
                duration=len(audio) / 1000,  # Convert milliseconds to seconds
                segments=[],
                words=[],
            )
        else:
            return Transcription(text=text)

    @staticmethod
    @trace_fn
    async def tts(
        *,
        model_name: str,
        input_text: str,
        tts_request: TextToSpeechRequest,
        user: UserIdentity,
        t: LocaleHandler,
    ) -> HttpxBinaryResponseContent:
        """
        Convert text to speech and return the audio content.
        Sends a TTS request to the designated model and streams the resulting audio bytes.
        """
        await OpenaiService._assert_model_access(user, model_name, t)

        tts_model_names = await OpenaiService._model_names_by_type("audio_speech", model_name)
        if len(tts_model_names) == 0:
            raise HTTPException(status_code=404, detail=f"Model {model_name} not found.")

        client: AsyncOpenAI = await LiteLLMService.openai_aclient_for_user(user)
        kwargs = OpenaiService._filter_kwargs(client.audio.speech.create, tts_request, user=user)

        return await client.audio.speech.create(input=input_text, **kwargs)

    @staticmethod
    def _extract_thread_and_display_id(
        chat_completion_request: ChatCompletionRequest,
    ) -> tuple[str | None, str | None]:
        thread_id = chat_completion_request.metadata.thread_id if chat_completion_request.metadata else None
        display_id = chat_completion_request.metadata.display_id if chat_completion_request.metadata else None
        return thread_id, display_id

    @staticmethod
    async def _agent_turn(
        chat_completion_request: ChatCompletionRequest, context: ApiPayloadContext
    ) -> tuple[list[ChatMessage], list[UserUploadedFile] | None]:
        """The messages and files the agent receives, with everything sent inline stored first.

        Images inside the messages and files sent as `file` parts are all checked before any is stored, so a refused
        request leaves nothing behind. Only what this request sent is checked and stored: with `reconstruct_history`
        the earlier messages come from the thread, where their images were stored on their own turn. A message that
        answers an open human-in-the-loop request becomes a response that carries text only, so its inline files and
        images are refused there before anything is stored, rather than stored and silently left out.
        """
        OpenaiService._refuse_audio_parts(chat_completion_request)
        messages = chat_completion_request.llama_index_messages
        reconstruct = bool(context.thread_id and chat_completion_request.metadata.reconstruct_history)
        if reconstruct and not messages:
            raise HTTPException(
                status_code=400, detail="At least one message is required when reconstruct_history is enabled."
            )
        sent = messages[-1:] if reconstruct else messages
        thread = await ChatService.existing_thread_of(context.user, str_to_object_id(context.thread_id))
        sent_files = chat_completion_request.inline_files()
        sends_images = any(isinstance(block, ImageBlock) for message in messages[-1:] for block in message.blocks)
        if (
            (sent_files or sends_images)
            and thread
            and PersistedAgentEventEntity.open_human_in_the_loop_requests_for_thread(str(thread.id))
        ):
            raise HTTPException(
                status_code=409,
                detail="This message answers a question the agent is waiting on, and such an answer cannot carry "
                "files or images. Answer it first, then send them with a new message.",
            )
        images = StoredImage.checked_all(sent, context)
        inline_files = await InlineFile.store_all(sent_files, context)
        await StoredImage.store_all(images, context)

        uploaded = chat_completion_request.metadata.files if chat_completion_request.metadata else None
        files = [*(uploaded or []), *inline_files] or None
        if reconstruct:
            return [*await OpenaiService._thread_history(context), *sent], files
        return messages, files

    @staticmethod
    def _refuse_audio_parts(chat_completion_request: ChatCompletionRequest) -> None:
        """Agents read text, images and files; an audio part would otherwise vanish without the caller noticing."""
        for message in chat_completion_request.message_dicts():
            content = message.get("content")
            if not isinstance(content, str | None) and any(
                isinstance(part, dict) and part.get("type") == "input_audio" for part in content
            ):
                raise HTTPException(
                    status_code=400,
                    detail="Agents do not accept audio content parts. Transcribe the audio with "
                    "/audio/transcriptions and send the text.",
                )

    @staticmethod
    async def _thread_history(context: ApiPayloadContext) -> list[ChatMessage]:
        history = await ThreadService.thread_as_message_history(
            str(str_to_object_id(context.thread_id)),
            primary_agent_class=context.agent_class,
            primary_agent_id=context.agent_id,
        )
        return [openai_message_to_llama_index(dict(message)) for message in history.messages]

    @staticmethod
    def _filter_kwargs(
        sdk_fn: Callable,
        fn_kwargs_model: BaseModel,
        user: UserIdentity | None = None,
        thread_id: str | None = None,
        display_id: str | None = None,
        locale: str | None = None,
    ) -> dict[str, Any]:
        """
        Wraps an SDK client's `chat.completions.create` method, intelligently preparing
        arguments from a Pydantic model instance.
        """
        sdk_method_signature = inspect.signature(sdk_fn)
        sdk_known_param_names = set(sdk_method_signature.parameters.keys())
        payload_dict = fn_kwargs_model.model_dump(exclude_unset=True)
        payload_dict["user"] = user.id

        sdk_call_kwargs: dict[str, Any] = {}

        for key, value in payload_dict.items():
            if key in sdk_known_param_names and key != "metadata":
                sdk_call_kwargs[key] = value

        metadata_tags = [
            f"{key}:{value}" for key, value in [("thread_id", thread_id), ("display_id", display_id)] if value
        ]

        sdk_call_kwargs["extra_body"] = {
            "litellm_session_id": thread_id,
            "guardrail_config": {"language": locale},
            "metadata": {"tags": metadata_tags},
        }
        sdk_call_kwargs["extra_headers"] = {}
        inject(sdk_call_kwargs["extra_headers"])

        return sdk_call_kwargs

    @staticmethod
    async def _model_names_by_type(
        model_type: Literal["chat", "embedding", "image_generation", "audio_transcription", "audio_speech"],
        model_name: str | None = None,
    ) -> list[str]:
        models = await LiteLLMProxySettings().httpx_aclient.get("/v1/model/info")
        candidates = [
            model["model_name"] for model in models.json()["data"] if model["model_info"]["mode"] == model_type
        ]
        return [name for name in candidates if not model_name or model_name == name]
