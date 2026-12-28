import hashlib
import json

from fastapi import HTTPException
from mongoengine.errors import NotUniqueError
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
from swiss_ai_hub.core.persistence import DefaultTenantAgentGrant, RoleEntity, TenantMetadataEntity

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file import AccessRulesFile
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file_parser import AccessRulesFileParser
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_record_status import (
    AccessRulesRecordStatus,
)
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_export_response import AccessRulesExportResponse
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_preview import AccessRulesImportPreview
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_request import AccessRulesImportRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_record import AccessRulesRecord
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_record_changes import AccessRulesRecordChanges
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_admin_service import TenantAdminService

_TENANT_NOT_FOUND = "Tenant not found."
_STATUS_ORDER = list(AccessRulesRecordStatus)


class TenantAccessRulesService:
    """Moves a tenant's access rules and roles in and out of a text file.

    The preview compares the file with the tenant rule by rule, and the import writes only the rules the admin picked
    from it. A role the file does not name, or tenant-level rules it has no ``tenant_rules`` section for, are listed
    but cannot be changed. An import never deletes a role and never changes an existing role's description.

    The rules for a tenant's own default assistant name an agent id chosen at random for that tenant, so they mean
    nothing elsewhere: export leaves them out, and an import always keeps the target tenant's own.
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
        return AccessRulesExportResponse(file_name=f"{tenant_id}-access-rules.yaml", content=file.to_yaml())

    @classmethod
    @trace_fn
    async def preview_import(cls, tenant_id: str, content: str) -> AccessRulesImportPreview:
        tenant = await TenantAdminService.editable_tenant(tenant_id)
        file = AccessRulesFileParser.parse(content)
        roles = RoleEntity.get_roles_for_tenant(tenant_id)
        return AccessRulesImportPreview(
            source_tenant_name=file.tenant_name,
            records=cls._records(tenant, roles, file),
            fingerprint=cls._fingerprint(tenant, roles),
        )

    @classmethod
    @trace_fn
    async def import_file(cls, tenant_id: str, request: AccessRulesImportRequest) -> AccessRulesImportPreview:
        """Validates the whole file and every picked rule before writing anything.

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
        cls._reject_misfits(records, request)

        applied: list[str] = []
        current_rules = {role.name: list(role.access_rules) for role in roles}
        for record in records:
            changes = request.roles.get(record.name) if record.name is not None else None
            if changes is None:
                continue
            if record.status is AccessRulesRecordStatus.NEW:
                cls._create_role(tenant_id, record, changes, applied)
            elif not changes.is_empty:
                cls._update_role(tenant_id, record.name, changes.apply_to(current_rules[record.name]), applied)
            else:
                continue
            applied.append(record.name)
        if request.tenant_rules and not request.tenant_rules.is_empty:
            TenantMetadataEntity.update_tenant_metadata(
                tenant_id=tenant_id, access_rules=request.tenant_rules.apply_to(list(tenant.access_rules))
            )
        return AccessRulesImportPreview(source_tenant_name=file.tenant_name, records=records, fingerprint=fingerprint)

    @staticmethod
    def _reject_misfits(records: list[AccessRulesRecord], request: AccessRulesImportRequest) -> None:
        """422 when a pick names a role or a rule the preview does not offer."""
        by_name = {record.name: record for record in records}
        unknown = sorted(set(request.roles) - set(by_name))
        if unknown:
            raise HTTPException(
                status_code=422, detail=f"Neither the file nor the tenant has a role named {', '.join(unknown)}."
            )
        picked: dict[str | None, AccessRulesRecordChanges] = {**request.roles}
        if request.tenant_rules:
            picked[None] = request.tenant_rules
        for name, changes in picked.items():
            misfits = changes.not_offered_by(by_name[name])
            if misfits:
                label = "the tenant-level rules" if name is None else f"role '{name}'"
                raise HTTPException(status_code=422, detail=f"This import cannot change '{misfits[0]}' in {label}.")

    @staticmethod
    def _stopped(reason: str, applied: list[str]) -> HTTPException:
        done = f" Already imported: {', '.join(applied)}." if applied else " No role was imported before it."
        return HTTPException(status_code=409, detail=f"{reason}{done} Preview the file again and import it again.")

    @classmethod
    def _create_role(
        cls, tenant_id: str, record: AccessRulesRecord, changes: AccessRulesRecordChanges, applied: list[str]
    ) -> None:
        try:
            RoleEntity.create_tenant_role(
                name=record.name,
                description=record.description,
                access_rules=changes.apply_to([]),
                tenant_id=tenant_id,
            )
        except NotUniqueError:
            raise cls._stopped(f"Role '{record.name}' was created while importing, and the import stopped.", applied)

    @classmethod
    def _update_role(cls, tenant_id: str, name: str, rules: list[str], applied: list[str]) -> None:
        if not RoleEntity.update_role(role_name=name, tenant_id=tenant_id, access_rules=rules):
            raise cls._stopped(f"Role '{name}' was deleted while importing, and the import stopped.", applied)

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
    def _compared(name: str | None, current: list[str], incoming: list[str] | None, own: set[str]) -> AccessRulesRecord:
        """One stored record next to the file's; ``incoming`` is None when the file does not mention it."""
        own_rules = [rule for rule in current if rule in own]
        comparable = [rule for rule in current if rule not in own]
        if incoming is None:
            return AccessRulesRecord(
                name=name,
                status=AccessRulesRecordStatus.NOT_IN_FILE,
                unchanged_rules=comparable,
                own_assistant_rules=own_rules,
            )
        to_add = [rule for rule in incoming if rule not in current]
        to_remove = [rule for rule in comparable if rule not in incoming]
        return AccessRulesRecord(
            name=name,
            status=AccessRulesRecordStatus.DIFFERS if to_add or to_remove else AccessRulesRecordStatus.SAME,
            rules_to_add=to_add,
            rules_to_remove=to_remove,
            unchanged_rules=[rule for rule in comparable if rule in incoming],
            own_assistant_rules=own_rules,
        )

    @classmethod
    def _records(
        cls, tenant: TenantMetadataEntity, roles: list[RoleEntity], file: AccessRulesFile
    ) -> list[AccessRulesRecord]:
        own = cls._own_assistant_rules(tenant)
        existing = {role.name for role in roles}
        incoming = {role.name: role.rules for role in file.roles}
        role_records = [
            AccessRulesRecord(
                name=role.name,
                status=AccessRulesRecordStatus.NEW,
                description=role.description,
                rules_to_add=role.rules,
            )
            for role in file.roles
            if role.name not in existing
        ]
        role_records += [
            cls._compared(role.name, list(role.access_rules), incoming.get(role.name), own) for role in roles
        ]
        role_records.sort(key=lambda record: _STATUS_ORDER.index(record.status))
        return [cls._compared(None, list(tenant.access_rules), file.tenant_rules, own), *role_records]
