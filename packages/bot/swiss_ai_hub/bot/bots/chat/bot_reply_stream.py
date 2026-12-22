from collections.abc import AsyncGenerator
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, SkipValidation
from swiss_ai_hub.core.events.agent import NoticeEvent
from swiss_ai_hub.core.routes import StreamingResources


class BotReplyStream(BaseModel):
    """A streamed answer and the notices of the run that produced it, complete once the chunks are exhausted."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    chunks: Annotated[AsyncGenerator[str], Field(description="The answer, chunk by chunk.")]
    resources: Annotated[
        SkipValidation[StreamingResources | None],
        Field(description="The run's resources, which collect its notices while the chunks stream; kept, not copied."),
    ] = None

    @property
    def notices(self) -> list[NoticeEvent]:
        return self.resources.notices if self.resources else []
