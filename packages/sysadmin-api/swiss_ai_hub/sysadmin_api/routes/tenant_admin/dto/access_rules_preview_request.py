from typing import Annotated

from pydantic import BaseModel, Field


class AccessRulesPreviewRequest(BaseModel):
    """An access rules file to compare with a tenant."""

    content: Annotated[str, Field(description="The text of an exported access rules file.", max_length=1_000_000)]
