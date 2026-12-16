from typing import Annotated

from pydantic import BaseModel, Field


class AccessRulesExportResponse(BaseModel):
    """A tenant's access rules file, returned as data so the browser saves it under the suggested name."""

    file_name: Annotated[str, Field(description="The suggested file name.")]
    content: Annotated[str, Field(description="The YAML text of the file.")]
