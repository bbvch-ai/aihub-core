from typing import Annotated

from pydantic import BaseModel, Field


class RoleRulesChange(BaseModel):
    """What an import does to one role named in the file."""

    name: Annotated[str, Field(description="The role name.")]
    is_new: Annotated[bool, Field(description="Whether the import creates the role.")]
    rules_added: Annotated[list[str], Field(description="Rules the role gains.")] = []
    rules_removed: Annotated[list[str], Field(description="Rules the role loses.")] = []
