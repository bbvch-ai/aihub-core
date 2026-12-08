from pydantic import BaseModel, ConfigDict, Field

from aihub_mods.global_mod_configuration import GlobalModConfiguration


class GlobalModSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    configuration: GlobalModConfiguration
    startup_epoch: int = Field(ge=0)
