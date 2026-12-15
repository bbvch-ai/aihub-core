from typing import Literal

from pydantic import BaseModel


class OpenWebuiModCommitResult(BaseModel):
    status: Literal["committed"] = "committed"
    version: int
    startup_epoch: int
