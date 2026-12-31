import asyncio
import json
import logging
from typing import Annotated, ClassVar

from nats.aio.client import Client as NATS
from nats.aio.msg import Msg
from nats.errors import NoRespondersError
from nats.errors import TimeoutError as NatsTimeoutError

from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.smart_tracer import get_tracer
from swiss_ai_hub.core.requester.abstract_requester import AbstractRequester, TRequest, TResponse
from swiss_ai_hub.core.requester.request_failed_error import RequestFailedError
from swiss_ai_hub.core.tracing.nats_message_headers import NATSMessageHeaders

logger = logging.getLogger(__name__)

_RPC_SUCCESS_ATTR = "rpc.success"


class NCRequester(AbstractRequester[TRequest, TResponse]):
    """
    NATS Core implementation of request-reply pattern.

    Uses nc.request() for synchronous request-response over NATS.
    Includes OpenTelemetry tracing and timeout handling.

    A request nobody answers is sent again, so requests must be safe to repeat. Each attempt waits long: a busy
    responder answers late, and a repeated request would queue behind the one it replaces. The repetition is for a
    request that got lost, or a responder that is not listening for a moment; one that stays away longer is reported.

    ### Example Usage:
    ```python
    requester = NCRequester[FetchConfigRequest, FetchConfigResponse](
        name="AgentConfig",
        nc=nats_client,
        response_cls=FetchConfigResponse,
    )

    response = await requester.request(
        FetchConfigRequest(agent_class="RAGAgent", agent_id="default"),
        subject="aihub.rpc.config.agent.RAGAgent.default",
    )
    ```
    """

    RETRY_DELAY_SECONDS: ClassVar[float] = 2.0

    def __init__(
        self,
        name: Annotated[str, "Name of the requester shown in otel"],
        nc: Annotated[NATS, "NATS client"],
        response_cls: Annotated[type[TResponse], "Response class for deserialization"],
        default_timeout_ms: Annotated[
            int, "Default timeout of one attempt in milliseconds"
        ] = AbstractRequester.ATTEMPT_TIMEOUT_MS,
        attempts: Annotated[int, "How often a request is sent before giving up"] = 2,
    ):
        super().__init__(name, response_cls, protocol="NATS", default_timeout_ms=default_timeout_ms)
        self.nc = nc
        self.attempts = attempts

    async def request(
        self,
        request: TRequest,
        subject: str,
        timeout_ms: int | None = None,
    ) -> TResponse:
        timeout = (timeout_ms or self.default_timeout_ms) / 1000.0  # Convert to seconds
        tracer = get_tracer(__name__)

        with tracer.start_as_current_span(
            f"{self.name}.request",
            attributes={
                "messaging.system": "nats",
                "messaging.destination": subject,
                "messaging.operation": "request",
                "rpc.request_type": request.__class__.__name__,
                "rpc.response_type": self.response_cls.__name__,
            },
        ) as span:
            try:
                # Serialize request
                serialized = request.model_dump_json()
                logger.debug(f"{self.name} sending request to {subject}: {serialized}")

                headers = NATSMessageHeaders().with_trace_context().to_dict()

                response_msg = await self._answer(subject, serialized.encode(), timeout, headers)

                self._raise_reported_error(subject, response_msg.data)

                # Deserialize response
                response = self.response_cls.model_validate_json(response_msg.data)

                span.set_attribute(_RPC_SUCCESS_ATTR, True)
                logger.debug(f"{self.name} received response from {subject}")

                return response

            except TimeoutError as unanswered:
                span.set_attribute(_RPC_SUCCESS_ATTR, False)
                span.set_attribute("rpc.error", "timeout")
                logger.warning(f"{self.name}: {unanswered}")
                raise

            except Exception as e:
                span.set_attribute(_RPC_SUCCESS_ATTR, False)
                span.record_exception(e)
                logger.exception(f"{self.name} request to {subject} failed: {e}")
                raise

    @staticmethod
    def _raise_reported_error(subject: str, data: bytes) -> None:
        """`NCResponder` reports a failed handler as an error reply. A response whose fields all have defaults would
        accept that reply as an empty answer."""
        reply = json.loads(data)
        if isinstance(reply, dict) and reply.keys() == {"error", "error_type"}:
            raise RequestFailedError(f"Request to {subject} failed: {reply['error_type']}: {reply['error']}")

    async def _answer(self, subject: str, payload: bytes, timeout: float, headers: dict[str, str]) -> Msg:
        """The first answer to the request, or a `TimeoutError` when no attempt gets one."""
        reason = ""
        for attempt in range(1, self.attempts + 1):
            try:
                return await self.nc.request(subject, payload, timeout=timeout, headers=headers)
            except NatsTimeoutError:
                reason = f"timed out after {timeout}s"
            except NoRespondersError:
                reason = "found no service listening"
            if attempt < self.attempts:
                logger.warning(f"{self.name} request to {subject} {reason}, sending it again")
                await asyncio.sleep(self.RETRY_DELAY_SECONDS)
        raise TimeoutError(f"Request to {subject} {reason}, {self.attempts} attempts")
