from typing import Annotated

from fastapi import HTTPException, status
from pydantic import BaseModel, Field
from swiss_ai_hub.core.form import ConfigAuthorizationViolation


class AccessRefusal(BaseModel):
    """The `detail` of a 403 that names what was refused, so every client lays it out alike: a one-line reason, the
    resources as a list, and what the user can do about it."""

    message: Annotated[str, Field(description="One line saying what was refused, in the caller's locale.")]
    items: Annotated[list[str], Field(description="The refused resources, by the names the user knows them by.")] = []
    hint: Annotated[str | None, Field(description="What the user can do about it, in the caller's locale.")] = None
    violations: Annotated[
        list[ConfigAuthorizationViolation] | None,
        Field(description="A refused configuration's violations, one per field and resource."),
    ] = None

    def as_http_exception(self) -> HTTPException:
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=self.model_dump(exclude_none=True))
