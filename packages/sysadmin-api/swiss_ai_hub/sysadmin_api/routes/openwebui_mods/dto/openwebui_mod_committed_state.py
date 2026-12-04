from pydantic import BaseModel
from swiss_ai_hub.core.infrastructure.openwebui import OpenWebuiModResolvedConfiguration


class OpenWebuiModCommittedState(BaseModel):
    configuration: OpenWebuiModResolvedConfiguration
    startup_epoch: int
