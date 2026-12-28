from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_record_status import (
    AccessRulesRecordStatus,
)


class AccessRulesRecord(BaseModel):
    """The tenant-level rules or one role, compared rule by rule between the file and the tenant."""

    name: Annotated[str | None, Field(description="The role name; None for the tenant-level rules.")]
    status: Annotated[AccessRulesRecordStatus, Field(description="How the file's record compares with the tenant.")]
    description: Annotated[
        str | None, Field(description="The description a new role is created with; None for every other record.")
    ] = None
    rules_to_add: Annotated[list[str], Field(description="Rules only the file has; an import may add them.")] = []
    rules_to_remove: Annotated[
        list[str], Field(description="Rules only the tenant has; an import may remove them.")
    ] = []
    unchanged_rules: Annotated[list[str], Field(description="The tenant's rules no import of this file changes.")] = []
    own_assistant_rules: Annotated[
        list[str],
        Field(description="Rules for the tenant's own default assistant, which an import always keeps."),
    ] = []
