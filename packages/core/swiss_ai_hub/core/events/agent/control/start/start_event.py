from typing import Annotated, Any, ClassVar

from pydantic import Field

from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.events.agent.aitl.agent_delegation import AgentDelegation
from swiss_ai_hub.core.events.agent.control_and_display_event import ControlAndDisplayEvent
from swiss_ai_hub.core.events.api_payload_context import ApiPayloadContext
from swiss_ai_hub.core.events.base_event import BaseEvent
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler


class StartEvent(ControlAndDisplayEvent):
    """
    An event signaling the start of a new run within a thread, providing initial context such as
    user messages, assistant responses, and locale settings.

    ### Why StartEvent?
    The start event - and all events inheriting from it - trigger a new workflow run. By inheriting
    from the StartEvent, initial context for the workflow can be set.

    By extending `ControlEvent`, `StartEvent` influences workflow steps - only `ControlEvent` types
    drive the flow. Other event types may provide data or UI updates but do not start or control runs.

    ### Agent Configuration
    The agent_id is NOT on the event - it comes from the NATS subject/topic. When events are
    published to `agent.<class>.<id>.<thread>...`, the AgentDispatcher extracts the agent_id
    from the topic and uses it to fetch configuration via NATS request-reply. This keeps
    StartEvent lightweight and decouples config management from event payloads.
    """

    _api_server_fields: ClassVar[frozenset[str]] = BaseEvent._api_server_fields | {"delegated_by"}

    delegated_by: Annotated[
        AgentDelegation | None,
        Field(description="The run that delegated this one through `AgentInTheLoop`, answered when this run ends."),
    ] = None
    user: Annotated[
        UserIdentity | None,
        Field(
            description="The user the run acts for; none on a scheduled run. Declared here because every caller sets "
            "it, the API as much as a delegating agent, and an undeclared one reaches the agent as an untyped dict.",
        ),
    ] = None
    locale: Annotated[str, Field(description="The locale the run answers in.")] = LocaleHandler.DEFAULT_LOCALE

    def to_context_dict(self) -> dict[str, Any]:
        """
        Returns a dictionary suitable for context injection, excluding internal event fields like
        event_id and created_at. This helps workflows pass only essential context to downstream steps.

        Dumped in JSON mode because the dispatcher writes every value here into `RunContext`, which
        serializes with `json.dumps` and reads back with `json.loads`. Python mode left the two halves
        inconsistent: a field of any type JSON cannot represent — a `datetime`, say — dumped fine here
        and then raised `TypeError` inside the store, killing the run before a single step executed.
        JSON mode is what the read path already returns, so it aligns them. `delegated_by` is left out: the
        dispatcher stores it itself, before the config is fetched, so a run failing on its config still answers.
        """
        non_private = {
            k: v for k, v in self.model_dump(mode="json", exclude={"delegated_by"}).items() if not k.startswith("_")
        }
        del non_private["event_id"]
        del non_private["created_at"]
        return non_private

    @classmethod
    def _api_server_data(cls, context: ApiPayloadContext) -> dict[str, Any]:
        """
        Every start event runs on behalf of the caller, in their locale. An API caller never names a delegating
        run: the answer would be published into that run.

        Note: agent_id is NOT included in the event. It comes from the NATS subject/topic
        that the event is published to. The AgentDispatcher extracts it from the topic
        and uses it to fetch configuration via RPC.
        """
        return {"user": context.user, "locale": context.locale, "delegated_by": None}
