from typing import Annotated

from pydantic import BaseModel, Field


class AccessResourceNode(BaseModel):
    """One concrete resource a templated guard is expanded over: an agent or process class, a class instance, a
    knowledge database or a namespace."""

    value: Annotated[str, Field(description="Identifier substituted for the guard's path parameter.")]
    label: Annotated[str, Field(description="Localised display name.")]
    icon: Annotated[str | None, Field(description="Iconify icon of a class, if it has one.")] = None
    is_conversational: Annotated[
        bool | None,
        Field(
            description="Set on agent instances only: whether the OpenAI-compatible chat path can reach it, "
            "which decides whether the access matrix counts that path's gate."
        ),
    ] = None
