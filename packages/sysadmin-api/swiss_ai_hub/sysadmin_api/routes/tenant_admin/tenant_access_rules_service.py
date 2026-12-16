from fastapi import HTTPException
from keycloak import KeycloakGetError
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file import AccessRulesFile
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file_parser import AccessRulesFileParser
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_import_mode import AccessRulesImportMode
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_preview import AccessRulesImportPreview
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.access_rules_import_request import AccessRulesImportRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.role_rules_change import RoleRulesChange

_TENANT_NOT_FOUND = "Tenant not found."


class TenantAccessRulesService:
    """Moves a tenant's access rules and roles in and out of a text file.

    The preview and the import compute the changes the same way, and only the import writes, so a cancelled
    preview leaves the tenant untouched. An import never deletes a role: roles missing from the file stay, and
    a file without a ``tenant_rules`` section leaves the tenant-level rules alone even when replacing.
    """

    @staticmethod
    @trace_fn
    def export_file(tenant_id: str) -> tuple[str, str]:
        """Returns the file name and the YAML text of the tenant's access rules."""
        tenant = TenantMetadataEntity.get_metadata_by_tenant_id(tenant_id)
        if not tenant:
            raise HTTPException(status_code=404, detail=_TENANT_NOT_FOUND)
        file = AccessRulesFile.from_tenant(tenant, RoleEntity.get_roles_for_tenant(tenant_id))
        return f"{tenant_id}-access-rules.yaml", file.to_yaml(tenant.name)

    @classmethod
    @trace_fn
    async def preview_import(cls, tenant_id: str, request: AccessRulesImportRequest) -> AccessRulesImportPreview:
        tenant = await cls._editable_tenant(tenant_id)
        file = AccessRulesFileParser.parse(request.content)
        return cls._changes(tenant, RoleEntity.get_roles_for_tenant(tenant_id), file, request.mode)

    @classmethod
    @trace_fn
    async def import_file(cls, tenant_id: str, request: AccessRulesImportRequest) -> AccessRulesImportPreview:
        """Validates the whole file before writing anything, then applies exactly the changes the preview lists."""
        tenant = await cls._editable_tenant(tenant_id)
        file = AccessRulesFileParser.parse(request.content)
        roles = RoleEntity.get_roles_for_tenant(tenant_id)
        changes = cls._changes(tenant, roles, file, request.mode)

        if changes.tenant_rules_added or changes.tenant_rules_removed:
            TenantMetadataEntity.update_tenant_metadata(
                tenant_id=tenant_id,
                access_rules=cls._merged(list(tenant.access_rules), file.tenant_rules or [], request.mode),
            )
        existing_by_name = {role.name: role for role in roles}
        for file_role in file.roles:
            existing = existing_by_name.get(file_role.name)
            if existing is None:
                RoleEntity.create_tenant_role(
                    name=file_role.name,
                    description=file_role.description,
                    access_rules=file_role.rules,
                    tenant_id=tenant_id,
                )
                continue
            merged = cls._merged(list(existing.access_rules), file_role.rules, request.mode)
            if merged != list(existing.access_rules):
                RoleEntity.update_role(role_name=file_role.name, tenant_id=tenant_id, access_rules=merged)
        return changes

    @staticmethod
    async def _editable_tenant(tenant_id: str) -> TenantMetadataEntity:
        tenant = TenantMetadataEntity.get_metadata_by_tenant_id(tenant_id)
        if not tenant:
            raise HTTPException(status_code=404, detail=_TENANT_NOT_FOUND)
        try:
            await KeycloakAdminService.get_tenant_group(tenant_id)
        except KeycloakGetError:
            raise HTTPException(
                status_code=409,
                detail=f"Tenant '{tenant_id}' is orphaned (Keycloak group missing) and cannot be edited.",
            )
        return tenant

    @staticmethod
    def _merged(current: list[str], incoming: list[str], mode: AccessRulesImportMode) -> list[str]:
        if mode is AccessRulesImportMode.REPLACE:
            return list(incoming)
        return current + [rule for rule in incoming if rule not in current]

    @classmethod
    def _changes(
        cls,
        tenant: TenantMetadataEntity,
        roles: list[RoleEntity],
        file: AccessRulesFile,
        mode: AccessRulesImportMode,
    ) -> AccessRulesImportPreview:
        current_tenant_rules = list(tenant.access_rules)
        new_tenant_rules = current_tenant_rules
        if file.tenant_rules is not None:
            new_tenant_rules = cls._merged(current_tenant_rules, file.tenant_rules, mode)
        existing_by_name = {role.name: role for role in roles}
        file_role_names = {role.name for role in file.roles}

        role_changes: list[RoleRulesChange] = []
        for file_role in file.roles:
            existing = existing_by_name.get(file_role.name)
            if existing is None:
                role_changes.append(RoleRulesChange(name=file_role.name, is_new=True, rules_added=file_role.rules))
                continue
            current = list(existing.access_rules)
            merged = cls._merged(current, file_role.rules, mode)
            if merged != current:
                role_changes.append(
                    RoleRulesChange(
                        name=file_role.name,
                        is_new=False,
                        rules_added=[rule for rule in merged if rule not in current],
                        rules_removed=[rule for rule in current if rule not in merged],
                    )
                )

        changed_names = {change.name for change in role_changes}
        return AccessRulesImportPreview(
            mode=mode,
            overlaps_existing=bool(file.tenant_rules and current_tenant_rules)
            or any(name in existing_by_name for name in file_role_names),
            tenant_rules_added=[rule for rule in new_tenant_rules if rule not in current_tenant_rules],
            tenant_rules_removed=[rule for rule in current_tenant_rules if rule not in new_tenant_rules],
            role_changes=role_changes,
            untouched_roles=[role.name for role in roles if role.name not in changed_names],
        )
