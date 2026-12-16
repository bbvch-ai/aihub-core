from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_import_mode import AccessRulesImportMode


class AccessRulesImportRequest(BaseModel):
    """An access rules file to preview or import into a tenant."""

    content: Annotated[str, Field(description="The text of an exported access rules file.", max_length=1_000_000)]
    mode: Annotated[
        AccessRulesImportMode,
        Field(description="Whether existing rules are kept and added to, or replaced by the file's."),
    ] = AccessRulesImportMode.ADD
