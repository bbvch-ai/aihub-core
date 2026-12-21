from enum import StrEnum

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_import_action import (
    AccessRulesImportAction,
)


class AccessRulesRecordStatus(StrEnum):
    """How a record of the file compares with the tenant, which decides the actions an admin may pick for it."""

    NEW = "new"
    EXISTS = "exists"
    SAME = "same"

    @property
    def allowed_actions(self) -> list[AccessRulesImportAction]:
        match self:
            case AccessRulesRecordStatus.NEW:
                return [AccessRulesImportAction.CREATE, AccessRulesImportAction.SKIP]
            case AccessRulesRecordStatus.EXISTS:
                return [AccessRulesImportAction.ADD, AccessRulesImportAction.REPLACE, AccessRulesImportAction.SKIP]
            case AccessRulesRecordStatus.SAME:
                return []

    @property
    def default_action(self) -> AccessRulesImportAction | None:
        """The action that adds without removing anything, so an untouched Apply never takes access away."""
        allowed = self.allowed_actions
        return allowed[0] if allowed else None
