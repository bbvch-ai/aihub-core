from fastapi import HTTPException
from keycloak import KeycloakGetError
from swiss_ai_hub.api.runners.lifetime.initialize_db import initialize_default_roles_for_tenant
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.infrastructure import AIHubSettings, UserSignupSettings
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.create_tenant_metadata_request import CreateTenantMetadataRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.tenant_response import TenantResponse
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.tenant_state import TenantState
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.update_tenant_metadata_request import UpdateTenantMetadataRequest

_TENANT_NOT_FOUND = "Tenant not found."


class TenantAdminService:
    """Handles tenant CRUD operations for system administrators.

    Tenants live in two places: Keycloak (group under ``/tenants/``) owns existence
    and user membership; MongoDB ``TenantMetadataEntity`` owns display metadata
    (name, description, access rules, roles for later members, Open WebUI mods). A tenant
    is only accessible to end users when it exists in both. Sysadmins can see orphaned
    metadata (MongoDB only) and delete it, but cannot edit it.
    """

    @staticmethod
    @trace_fn
    async def list_tenants() -> list[TenantResponse]:
        """Active tenants (both sources) + orphaned tenants (Mongo-only) for the sysadmin view.

        Keycloak-only IDs (unconfigured) are served by ``list_unconfigured_tenant_ids``.
        """
        keycloak_groups = await KeycloakAdminService.get_all_tenant_groups()
        keycloak_ids = {g.name for g in keycloak_groups}
        result: list[TenantResponse] = []
        for entity in await TenantMetadataEntity.get_all_metadata():
            state = TenantState.ACTIVE if entity.id in keycloak_ids else TenantState.ORPHANED
            result.append(TenantResponse.from_entity(entity, state=state))
        return result

    @staticmethod
    @trace_fn
    async def list_unconfigured_tenant_ids() -> list[str]:
        """Keycloak tenant IDs that don't yet have MongoDB metadata."""
        keycloak_groups = await KeycloakAdminService.get_all_tenant_groups()
        keycloak_ids = {g.name for g in keycloak_groups}
        configured_ids = {t.id for t in await TenantMetadataEntity.get_all_metadata()}
        return sorted(keycloak_ids - configured_ids)

    @staticmethod
    @trace_fn
    async def get_tenant(tenant_id: str) -> TenantResponse:
        """Retrieves a single tenant and its state.

        ``KeycloakGetError`` is used here as control flow: its absence means the group
        exists (ACTIVE), its presence means the group is gone (ORPHANED).
        """
        entity = await TenantMetadataEntity.get_metadata_by_tenant_id(tenant_id)
        if not entity:
            raise HTTPException(status_code=404, detail=_TENANT_NOT_FOUND)

        try:
            await KeycloakAdminService.get_tenant_group(tenant_id)
            state = TenantState.ACTIVE
        except KeycloakGetError:
            state = TenantState.ORPHANED

        return TenantResponse.from_entity(entity, state=state)

    @staticmethod
    @trace_fn
    async def create_tenant_metadata(data: CreateTenantMetadataRequest) -> TenantResponse:
        """Attaches metadata to an existing Keycloak tenant group.

        Ordering invariant: validation runs first, then the idempotent side effects
        (role seeding, superuser membership), and the metadata row is written last.
        On any failure the tenant stays Unconfigured — a retry re-enters here and
        completes cleanly because the side effects are idempotent. This keeps the
        three-state invariant (Active / Orphaned / Unconfigured) intact; a
        partially-configured state is not reachable.
        """
        try:
            await KeycloakAdminService.get_tenant_group(data.tenant_id)
        except KeycloakGetError:
            raise HTTPException(
                status_code=400,
                detail=f"Keycloak tenant group '{data.tenant_id}' does not exist.",
            )

        if await TenantMetadataEntity.get_metadata_by_tenant_id(data.tenant_id):
            raise HTTPException(
                status_code=409,
                detail=f"Tenant '{data.tenant_id}' is already configured.",
            )

        if await TenantMetadataEntity.get_metadata_by_tenant_name(data.name):
            raise HTTPException(
                status_code=409,
                detail=f"Tenant with name '{data.name}' already exists.",
            )

        await initialize_default_roles_for_tenant(data.tenant_id)
        await KeycloakAdminService.assign_superuser_to_tenant(data.tenant_id)

        entity = await TenantMetadataEntity.create_tenant_metadata(
            tenant_id=data.tenant_id,
            name=data.name,
            description=data.description,
            access_rules=[AccessChecker.normalize_model_access_rule(rule) for rule in data.access_rules or []],
            lcdm_tenant_id=data.lcdm_tenant_id,
            later_member_roles=UserSignupSettings().later_member_roles_for_new_tenant(
                AIHubSettings().CREATE_DEFAULT_ROLES
            ),
        )
        return TenantResponse.from_entity(entity, state=TenantState.ACTIVE)

    @staticmethod
    @trace_fn
    async def is_configured(tenant_id: str) -> bool:
        return await TenantMetadataEntity.get_metadata_by_tenant_id(tenant_id) is not None

    @staticmethod
    @trace_fn
    async def provision_tenant(data: CreateTenantMetadataRequest) -> TenantResponse:
        """Idempotently provision a tenant end-to-end: create the Keycloak group if missing,
        then create-or-update its metadata (upsert).

        Unlike ``create_tenant_metadata`` (which requires a pre-existing group and rejects
        duplicates), this is built for an external source of truth (e.g. the LCDM Hub) that
        pushes its tenants in and re-runs the sync repeatedly: every side effect is idempotent
        so the same call can be replayed safely. The tenant hierarchy is flattened — each pushed
        tenant becomes its own flat group under ``/tenants/``. A new tenant without explicit rules
        must already carry the instance default ceiling (resolved by the controller).
        """
        by_name = await TenantMetadataEntity.get_metadata_by_tenant_name(data.name)
        if by_name and by_name.id != data.tenant_id:
            raise HTTPException(
                status_code=409,
                detail=f"Tenant with name '{data.name}' already exists for a different tenant id.",
            )

        await KeycloakAdminService.create_tenant_group(data.tenant_id)
        await initialize_default_roles_for_tenant(data.tenant_id)
        await KeycloakAdminService.assign_superuser_to_tenant(data.tenant_id)

        normalized_rules = (
            [AccessChecker.normalize_model_access_rule(rule) for rule in data.access_rules]
            if data.access_rules is not None
            else None
        )
        if await TenantMetadataEntity.get_metadata_by_tenant_id(data.tenant_id):
            # Omitted rules leave the ceiling untouched, so a re-sync never overwrites one an admin has customized.
            entity = await TenantMetadataEntity.update_tenant_metadata(
                tenant_id=data.tenant_id,
                name=data.name,
                description=data.description,
                access_rules=normalized_rules,
                lcdm_tenant_id=data.lcdm_tenant_id,
            )
        else:
            entity = await TenantMetadataEntity.create_tenant_metadata(
                tenant_id=data.tenant_id,
                name=data.name,
                description=data.description,
                access_rules=normalized_rules,
                lcdm_tenant_id=data.lcdm_tenant_id,
                later_member_roles=UserSignupSettings().later_member_roles_for_new_tenant(
                    AIHubSettings().CREATE_DEFAULT_ROLES
                ),
            )
        return TenantResponse.from_entity(entity, state=TenantState.ACTIVE)

    @staticmethod
    @trace_fn
    async def update_tenant_metadata(tenant_id: str, data: UpdateTenantMetadataRequest) -> TenantResponse:
        """Updates MongoDB metadata for an active tenant.

        Orphaned tenants are read-only (409). ``KeycloakGetError`` signals the orphan.
        """
        existing = await TenantMetadataEntity.get_metadata_by_tenant_id(tenant_id)
        if not existing:
            raise HTTPException(status_code=404, detail=_TENANT_NOT_FOUND)

        try:
            await KeycloakAdminService.get_tenant_group(tenant_id)
        except KeycloakGetError:
            raise HTTPException(
                status_code=409,
                detail=f"Tenant '{tenant_id}' is orphaned (Keycloak group missing) and cannot be edited.",
            )

        entity = await TenantMetadataEntity.update_tenant_metadata(
            tenant_id=tenant_id,
            name=data.name,
            description=data.description,
            access_rules=(
                [AccessChecker.normalize_model_access_rule(rule) for rule in data.access_rules]
                if data.access_rules is not None
                else None
            ),
        )
        if not entity:
            raise HTTPException(status_code=404, detail=_TENANT_NOT_FOUND)
        return TenantResponse.from_entity(entity, state=TenantState.ACTIVE)

    @staticmethod
    @trace_fn
    async def delete_tenant_metadata(tenant_id: str) -> None:
        """Removes the MongoDB metadata. Allowed on both ACTIVE and ORPHANED tenants.

        The Keycloak group (if present) is left untouched — cleanup is managed via
        the Keycloak admin console. The last remaining tenant cannot be deleted,
        otherwise the platform would end up with zero tenants and no user could do
        anything.

        Race-safety: a naive count-then-delete races under concurrent deletes (two
        sysadmins each see ``count == 2``, both proceed, platform ends up empty).
        We snapshot, atomic-delete, re-count, restore the row on a post-violation,
        and only cascade once the invariant is confirmed. The cascade is deferred
        past the re-count because it is irreversible, and the restore would
        otherwise be impossible. The invariant ``count >= 1`` holds after all
        concurrent deletes resolve.
        """
        snapshot = await TenantMetadataEntity.snapshot_tenant_metadata(tenant_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail=_TENANT_NOT_FOUND)

        if await TenantMetadataEntity.count_tenants() <= 1:
            raise HTTPException(
                status_code=409,
                detail="Cannot delete the last remaining tenant; the platform must always have at least one.",
            )

        if not await TenantMetadataEntity.delete_tenant_metadata(tenant_id):
            raise HTTPException(status_code=404, detail=_TENANT_NOT_FOUND)

        if await TenantMetadataEntity.count_tenants() == 0:
            await TenantMetadataEntity.restore_tenant_metadata(snapshot)
            raise HTTPException(
                status_code=409,
                detail="Cannot delete the last remaining tenant; a concurrent delete already removed the other.",
            )

        await TenantMetadataEntity.cascade_delete_tenant_data(tenant_id)
