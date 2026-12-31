from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class OpenWebuiModWorkerHeartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    instance_id: Annotated[str, Field(min_length=1, max_length=255)]
    pid: Annotated[int, Field(gt=0)]
    version: Annotated[int, Field(ge=0)]
    startup_epoch: Annotated[int, Field(ge=0)]
    ready: bool
    error: Annotated[str | None, Field(max_length=2000)] = None
