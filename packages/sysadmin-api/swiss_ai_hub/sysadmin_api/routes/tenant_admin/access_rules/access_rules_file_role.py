from typing import Annotated

from pydantic import BaseModel, Field


class AccessRulesFileRole(BaseModel):
    """One role as written in an access rules file."""

    name: Annotated[str, Field(description="The role name, unique within the tenant.")]
    description: Annotated[str, Field(description="A short description of the role's purpose.")]
    rules: Annotated[list[str], Field(description="The access rules the role grants.")] = []
