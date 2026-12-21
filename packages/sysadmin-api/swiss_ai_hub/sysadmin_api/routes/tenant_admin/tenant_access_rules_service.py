import hashlib
import json

from fastapi import HTTPException
from mongoengine.errors import NotUniqueError
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
from swiss_ai_hub.core.persistence import DefaultTenantAgentGrant, RoleEntity, TenantMetadataEntity

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file import AccessRulesFile
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file_parser import AccessRulesFileParser
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file_role import AccessRulesFileRole
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_import_action import (
    AccessRulesImportAction,
)
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_record_status import (
    AccessRulesRecordStatus,
)
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_export_response import AccessRulesExportResponse
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_preview import AccessRulesImportPreview
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_request import AccessRulesImportRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_record import AccessRulesRecord
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_record_outcome import AccessRulesRecordOutcome
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_admin_service import TenantAdminService

_TENANT_NOT_FOUND = "Tenant not found."
_STATUS_ORDER = [AccessRulesRecordStatus.NEW, AccessRulesRecordStatus.EXISTS, AccessRulesRecordStatus.SAME]


class TenantAccessRulesService:
    """Moves a tenant's access rules and roles in and out of a text file.

    The preview lists each record of the file with its outcome for every action the admin may pick, and the import
    writes the outcomes of the picked actions, computed the same way. Only the import writes, so a cancelled preview
    leaves the tenant untouched. No action deletes a role, and a file without a ``tenant_rules`` section has no
    tenant-level record at all.

    The rules for a tenant's own default assistant name an agent id chosen at random for that tenant, so they mean
    nothing elsewhere: export leaves them out, and every outcome keeps the target tenant's own.
    """

    @classmethod
    @trace_fn
    def export_file(cls, tenant_id: str) -> AccessRulesExportResponse:
        tenant = TenantMetadataEntity.get_metadata_by_tenant_id(tenant_id)
        if not tenant:
            raise HTTPException(status_code=404, detail=_TENANT_NOT_FOUND)
        own_assistant = cls._own_assistant_rules(tenant)
        file = AccessRulesFile.from_tenant(tenant, RoleEntity.get_roles_for_tenant(tenant_id))
        file.tenant_rules = [rule for rule in file.tenant_rules or [] if rule not in own_assistant]
        for role in file.roles:
            role.rules = [rule for rule in role.rules if rule not in own_assistant]
        return AccessRulesExportResponse(file_name=f"{tenant_id}-access-rules.yaml", content=file.to_yaml(tenant.name))

    @classmethod
    @trace_fn
    async def preview_import(cls, tenant_id: str, content: str) -> AccessRulesImportPreview:
        tenant = await TenantAdminService.editable_tenant(tenant_id)
        file = AccessRulesFileParser.parse(content)
        roles = RoleEntity.get_roles_for_tenant(tenant_id)
        return AccessRulesImportPreview(
            records=cls._records(tenant, roles, file), fingerprint=cls._fingerprint(tenant, roles)
        )

    @classmethod
    @trace_fn
    async def import_file(cls, tenant_id: str, request: AccessRulesImportRequest) -> AccessRulesImportPreview:
        """Validates the whole file and every picked action before writing, then writes their outcomes.

        The writes are not one transaction. Roles go first and the tenant-level rules last, so a failure part way
        leaves the tenant no wider than before: role rules only take effect within the tenant-level rules.
        """
        tenant = await TenantAdminService.editable_tenant(tenant_id)
        file = AccessRulesFileParser.parse(request.content)
        roles = RoleEntity.get_roles_for_tenant(tenant_id)
        fingerprint = cls._fingerprint(tenant, roles)
        if request.preview_fingerprint is not None and request.preview_fingerprint != fingerprint:
            raise HTTPException(
                status_code=409,
                detail="The tenant's rules or roles changed after the preview, so nothing was imported. "
                "Preview the file again and import it again.",
            )
        records = cls._records(tenant, roles, file)
        picked = cls._picked_actions(records, request)
        descriptions = {role.name: role.description for role in file.roles}

        applied: list[str] = []
        for record in records:
            action = picked.get(record.name)
            if record.name is None or action is None or action is AccessRulesImportAction.SKIP:
                continue
            cls._write_role(tenant_id, record, action, descriptions[record.name], applied)
            applied.append(record.name)
        tenant_record = next((record for record in records if record.name is None), None)
        tenant_action = picked.get(None)
        if tenant_record and tenant_action and tenant_record.outcomes[tenant_action].changes_anything:
            TenantMetadataEntity.update_tenant_metadata(
                tenant_id=tenant_id, access_rules=tenant_record.outcomes[tenant_action].rules
            )
        return AccessRulesImportPreview(records=records, fingerprint=fingerprint)

    @staticmethod
    def _picked_actions(
        records: list[AccessRulesRecord], request: AccessRulesImportRequest
    ) -> dict[str | None, AccessRulesImportAction]:
        """Each record's action, its default where the admin picked none; 422 when one does not fit its status."""
        names = {record.name for record in records if record.name is not None}
        unknown = sorted(set(request.role_actions) - names)
        if unknown:
            raise HTTPException(status_code=422, detail=f"The file has no role named {', '.join(unknown)}.")
        picked: dict[str | None, AccessRulesImportAction] = {}
        for record in records:
            action = request.tenant_rules_action if record.name is None else request.role_actions.get(record.name)
            if action is not None and action not in record.allowed_actions:
                label = "the tenant-level rules" if record.name is None else f"role '{record.name}'"
                raise HTTPException(
                    status_code=422, detail=f"'{action}' is not possible for {label} ({record.status})."
                )
            chosen = action or record.default_action
            if chosen is not None:
                picked[record.name] = chosen
        return picked

    @staticmethod
    def _stopped(reason: str, applied: list[str]) -> HTTPException:
        done = f" Already imported: {', '.join(applied)}." if applied else " No role was imported before it."
        return HTTPException(status_code=409, detail=f"{reason}{done} Preview the file again and import it again.")

    @classmethod
    def _write_role(
        cls,
        tenant_id: str,
        record: AccessRulesRecord,
        action: AccessRulesImportAction,
        description: str,
        applied: list[str],
    ) -> None:
        outcome = record.outcomes[action]
        if action is AccessRulesImportAction.CREATE:
            try:
                RoleEntity.create_tenant_role(
                    name=record.name, description=description, access_rules=outcome.rules, tenant_id=tenant_id
                )
            except NotUniqueError:
                raise cls._stopped(
                    f"Role '{record.name}' was created while importing, and the import stopped.", applied
                )
            return
        if outcome.changes_anything and not RoleEntity.update_role(
            role_name=record.name, tenant_id=tenant_id, description=outcome.description, access_rules=outcome.rules
        ):
            raise cls._stopped(f"Role '{record.name}' was deleted while importing, and the import stopped.", applied)

    @staticmethod
    def _fingerprint(tenant: TenantMetadataEntity, roles: list[RoleEntity]) -> str:
        """Identifies the stored state an import reads, so a write can refuse to act on a changed tenant."""
        state = {
            "tenant_rules": list(tenant.access_rules),
            "roles": sorted([role.name, role.description, list(role.access_rules)] for role in roles),
        }
        return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()

    @staticmethod
    def _own_assistant_rules(tenant: TenantMetadataEntity) -> set[str]:
        if not tenant.default_agent_id:
            return set()
        return {
            AccessChecker.agent_instance_user_rule(DefaultTenantAgentGrant.AGENT_CLASS, tenant.default_agent_id),
            AccessChecker.agent_instance_admin_rule(DefaultTenantAgentGrant.AGENT_CLASS, tenant.default_agent_id),
        }

    @staticmethod
    def _existing_outcomes(
        current: list[str],
        incoming: list[str],
        kept: set[str],
        current_description: str | None = None,
        file_description: str | None = None,
    ) -> dict[AccessRulesImportAction, AccessRulesRecordOutcome]:
        """Add keeps the record's own rules and description; Replace takes the file's but keeps the tenant's own
        default-assistant rules."""
        added = current + [rule for rule in incoming if rule not in current]
        replaced = incoming + [rule for rule in current if rule in kept and rule not in incoming]
        stored_description = (current_description or "").strip()
        new_description = file_description if file_description != stored_description else None
        return {
            AccessRulesImportAction.ADD: AccessRulesRecordOutcome.from_rules(current, added),
            AccessRulesImportAction.REPLACE: AccessRulesRecordOutcome.from_rules(current, replaced, new_description),
            AccessRulesImportAction.SKIP: AccessRulesRecordOutcome.from_rules(current, current),
        }

    @classmethod
    def _record(
        cls,
        name: str | None,
        current: list[str],
        outcomes: dict[AccessRulesImportAction, AccessRulesRecordOutcome],
    ) -> AccessRulesRecord:
        if AccessRulesImportAction.CREATE in outcomes:
            status = AccessRulesRecordStatus.NEW
        elif any(outcome.changes_anything for outcome in outcomes.values()):
            status = AccessRulesRecordStatus.EXISTS
        else:
            status = AccessRulesRecordStatus.SAME
        allowed = status.allowed_actions
        return AccessRulesRecord(
            name=name,
            status=status,
            current_rules=current,
            allowed_actions=allowed,
            default_action=status.default_action,
            outcomes={action: outcome for action, outcome in outcomes.items() if action in allowed},
        )

    @classmethod
    def _role_record(
        cls, file_role: AccessRulesFileRole, existing: RoleEntity | None, kept: set[str]
    ) -> AccessRulesRecord:
        if existing is None:
            outcomes = {
                AccessRulesImportAction.CREATE: AccessRulesRecordOutcome.from_rules(
                    [], file_role.rules, file_role.description
                ),
                AccessRulesImportAction.SKIP: AccessRulesRecordOutcome(rules=[]),
            }
            return cls._record(file_role.name, [], outcomes)
        current = list(existing.access_rules)
        outcomes = cls._existing_outcomes(current, file_role.rules, kept, existing.description, file_role.description)
        return cls._record(file_role.name, current, outcomes)

    @classmethod
    def _records(
        cls, tenant: TenantMetadataEntity, roles: list[RoleEntity], file: AccessRulesFile
    ) -> list[AccessRulesRecord]:
        kept = cls._own_assistant_rules(tenant)
        existing_by_name = {role.name: role for role in roles}
        role_records = [cls._role_record(role, existing_by_name.get(role.name), kept) for role in file.roles]
        role_records.sort(key=lambda record: _STATUS_ORDER.index(record.status))
        if file.tenant_rules is None:
            return role_records
        current = list(tenant.access_rules)
        tenant_record = cls._record(None, current, cls._existing_outcomes(current, file.tenant_rules, kept))
        return [tenant_record, *role_records]
