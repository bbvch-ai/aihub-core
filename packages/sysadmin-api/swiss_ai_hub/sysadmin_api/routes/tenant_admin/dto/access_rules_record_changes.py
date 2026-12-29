from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_record import AccessRulesRecord


class AccessRulesRecordChanges(BaseModel):
    """The rules an admin picked to add to and remove from the tenant-level rules or one role."""

    add: Annotated[list[str], Field(description="Rules to add, out of the record's rules_to_add.")] = []
    remove: Annotated[list[str], Field(description="Rules to remove, out of the record's rules_to_remove.")] = []

    def not_offered_by(self, record: AccessRulesRecord) -> list[str]:
        return [
            *(rule for rule in self.add if rule not in record.rules_to_add),
            *(rule for rule in self.remove if rule not in record.rules_to_remove),
        ]

    def apply_to(self, current: list[str]) -> list[str]:
        return [
            *(rule for rule in current if rule not in self.remove),
            *(rule for rule in dict.fromkeys(self.add) if rule not in current),
        ]

    @property
    def is_empty(self) -> bool:
        return not (self.add or self.remove)
