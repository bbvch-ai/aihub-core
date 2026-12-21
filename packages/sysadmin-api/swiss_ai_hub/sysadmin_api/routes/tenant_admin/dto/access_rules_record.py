from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_import_action import (
    AccessRulesImportAction,
)
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_record_status import (
    AccessRulesRecordStatus,
)
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_record_outcome import AccessRulesRecordOutcome


class AccessRulesRecord(BaseModel):
    """One record of an import: the tenant-level rules or one role named in the file."""

    name: Annotated[str | None, Field(description="The role name; None for the tenant-level rules.")]
    status: Annotated[AccessRulesRecordStatus, Field(description="How the file's record compares with the tenant.")]
    current_rules: Annotated[list[str], Field(description="The record's rules in the tenant now.")] = []
    allowed_actions: Annotated[list[AccessRulesImportAction], Field(description="Actions the admin may pick.")] = []
    default_action: Annotated[
        AccessRulesImportAction | None, Field(description="The action used when the admin picks none.")
    ] = None
    outcomes: Annotated[
        dict[AccessRulesImportAction, AccessRulesRecordOutcome],
        Field(description="The record after each allowed action."),
    ] = {}
