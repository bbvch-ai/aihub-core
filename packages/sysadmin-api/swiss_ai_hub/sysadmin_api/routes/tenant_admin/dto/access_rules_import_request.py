from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_import_action import (
    AccessRulesImportAction,
)


class AccessRulesImportRequest(BaseModel):
    """An access rules file to import, with the action the admin picked for each record.

    A record left out gets its default action, which never removes a rule.
    """

    content: Annotated[str, Field(description="The text of an exported access rules file.", max_length=1_000_000)]
    tenant_rules_action: Annotated[
        AccessRulesImportAction | None, Field(description="The action for the tenant-level rules.")
    ] = None
    role_actions: Annotated[
        dict[str, AccessRulesImportAction], Field(description="The action for each role, by role name.")
    ] = {}
    preview_fingerprint: Annotated[
        str | None,
        Field(description="The fingerprint of the preview the picks were made on; a changed tenant is rejected."),
    ] = None
