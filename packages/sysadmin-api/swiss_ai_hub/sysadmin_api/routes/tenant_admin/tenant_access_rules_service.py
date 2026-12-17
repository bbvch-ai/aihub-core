from fastapi import HTTPException
from mongoengine.errors import NotUniqueError
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
from swiss_ai_hub.core.persistence import DefaultTenantAgentGrant, RoleEntity, TenantMetadataEntity

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file import AccessRulesFile
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file_parser import AccessRulesFileParser
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file_role import AccessRulesFileRole
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_import_mode import AccessRulesImportMode
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_export_response import AccessRulesExportResponse
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_preview import AccessRulesImportPreview
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_request import AccessRulesImportRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.role_rules_change import RoleRulesChange
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_admin_service import TenantAdminService

_TENANT_NOT_FOUND = "Tenant not found."


class TenantAccessRulesService:
    """Moves a tenant's access rules and roles in and out of a text file.

    The preview and the import compute the changes the same way, and only the import writes, so a cancelled
    preview leaves the tenant untouched. An import never deletes a role: roles missing from the file stay, and
    a file without a ``tenant_rules`` section leaves the tenant-level rules alone even when replacing.

    The rules for a tenant's own default assistant name an agent id chosen at random for that tenant, so they mean
    nothing elsewhere: export leaves them out, and import keeps the target tenant's own in either mode.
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
    async def preview_import(cls, tenant_id: str, request: AccessRulesImportRequest) -> AccessRulesImportPreview:
        tenant = await TenantAdminService.editable_tenant(tenant_id)
        file = AccessRulesFileParser.parse(request.content)
        return cls._changes(tenant, RoleEntity.get_roles_for_tenant(tenant_id), file, request.mode)

    @classmethod
    @trace_fn
    async def import_file(cls, tenant_id: str, request: AccessRulesImportRequest) -> AccessRulesImportPreview:
        """Validates the whole file before writing, then writes the changes the preview lists.

        The writes are not one transaction. Roles go first and the tenant-level rules last, so a failure part way
        leaves the tenant no wider than before: role rules only take effect within the tenant-level rules.
        """
        tenant = await TenantAdminService.editable_tenant(tenant_id)
        file = AccessRulesFileParser.parse(request.content)
        roles = RoleEntity.get_roles_for_tenant(tenant_id)
        changes = cls._changes(tenant, roles, file, request.mode)
        kept = cls._own_assistant_rules(tenant)
        existing_by_name = {role.name: role for role in roles}

        for file_role in file.roles:
            cls._write_role(tenant_id, file_role, existing_by_name.get(file_role.name), request.mode, kept)
        if changes.tenant_rules_added or changes.tenant_rules_removed:
            TenantMetadataEntity.update_tenant_metadata(
                tenant_id=tenant_id,
                access_rules=cls._merged(list(tenant.access_rules), file.tenant_rules or [], request.mode, kept),
            )
        return changes

    @classmethod
    def _write_role(
        cls,
        tenant_id: str,
        file_role: AccessRulesFileRole,
        existing: RoleEntity | None,
        mode: AccessRulesImportMode,
        kept: set[str],
    ) -> None:
        if existing is None:
            try:
                RoleEntity.create_tenant_role(
                    name=file_role.name,
                    description=file_role.description,
                    access_rules=file_role.rules,
                    tenant_id=tenant_id,
                )
            except NotUniqueError:
                raise HTTPException(
                    status_code=409,
                    detail=f"Role '{file_role.name}' was created while importing, and the import stopped there. "
                    "Roles before it in the file were already imported; preview the file again and import it again.",
                )
            return
        current = list(existing.access_rules)
        merged = cls._merged(current, file_role.rules, mode, kept)
        description = cls._new_description(existing, file_role, mode)
        if merged != current or description is not None:
            RoleEntity.update_role(
                role_name=file_role.name, tenant_id=tenant_id, description=description, access_rules=merged
            )

    @staticmethod
    def _own_assistant_rules(tenant: TenantMetadataEntity) -> set[str]:
        if not tenant.default_agent_id:
            return set()
        return {
            AccessChecker.agent_instance_user_rule(DefaultTenantAgentGrant.AGENT_CLASS, tenant.default_agent_id),
            AccessChecker.agent_instance_admin_rule(DefaultTenantAgentGrant.AGENT_CLASS, tenant.default_agent_id),
        }

    @staticmethod
    def _merged(current: list[str], incoming: list[str], mode: AccessRulesImportMode, kept: set[str]) -> list[str]:
        if mode is AccessRulesImportMode.REPLACE:
            return incoming + [rule for rule in current if rule in kept and rule not in incoming]
        return current + [rule for rule in incoming if rule not in current]

    @staticmethod
    def _new_description(
        existing: RoleEntity, file_role: AccessRulesFileRole, mode: AccessRulesImportMode
    ) -> str | None:
        """Only Replace takes the file's description for a role that exists; Add keeps the role's own."""
        if mode is AccessRulesImportMode.REPLACE and file_role.description != existing.description:
            return file_role.description
        return None

    @classmethod
    def _role_changes(
        cls,
        roles: list[RoleEntity],
        file: AccessRulesFile,
        mode: AccessRulesImportMode,
        kept: set[str],
    ) -> list[RoleRulesChange]:
        existing_by_name = {role.name: role for role in roles}
        changes: list[RoleRulesChange] = []
        for file_role in file.roles:
            existing = existing_by_name.get(file_role.name)
            if existing is None:
                changes.append(
                    RoleRulesChange(
                        name=file_role.name,
                        is_new=True,
                        rules_added=file_role.rules,
                        description=file_role.description,
                    )
                )
                continue
            current = list(existing.access_rules)
            merged = cls._merged(current, file_role.rules, mode, kept)
            description = cls._new_description(existing, file_role, mode)
            if merged != current or description is not None:
                changes.append(
                    RoleRulesChange(
                        name=file_role.name,
                        is_new=False,
                        rules_added=[rule for rule in merged if rule not in current],
                        rules_removed=[rule for rule in current if rule not in merged],
                        description=description,
                    )
                )
        return changes

    @classmethod
    def _changes(
        cls,
        tenant: TenantMetadataEntity,
        roles: list[RoleEntity],
        file: AccessRulesFile,
        mode: AccessRulesImportMode,
    ) -> AccessRulesImportPreview:
        kept = cls._own_assistant_rules(tenant)
        current_tenant_rules = list(tenant.access_rules)
        new_tenant_rules = current_tenant_rules
        if file.tenant_rules is not None:
            new_tenant_rules = cls._merged(current_tenant_rules, file.tenant_rules, mode, kept)
        role_changes = cls._role_changes(roles, file, mode, kept)
        existing_names = {role.name for role in roles}
        changed_names = {change.name for change in role_changes}
        return AccessRulesImportPreview(
            mode=mode,
            overlaps_existing=bool(file.tenant_rules and current_tenant_rules)
            or any(role.name in existing_names for role in file.roles),
            tenant_rules_added=[rule for rule in new_tenant_rules if rule not in current_tenant_rules],
            tenant_rules_removed=[rule for rule in current_tenant_rules if rule not in new_tenant_rules],
            role_changes=role_changes,
            untouched_roles=[role.name for role in roles if role.name not in changed_names],
        )
