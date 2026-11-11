from copy import deepcopy
from datetime import UTC, datetime
from typing import Any, Self

from mongoengine import DateTimeField, Document, EmbeddedDocumentField, IntField, ListField, NotUniqueError, StringField, signals

from swiss_ai_hub.core.i18n.locale_string import LocaleString
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
from swiss_ai_hub.core.persistence.i18n.locale_string_entity import LocaleStringEntity


class TenantMetadataEntity(Document):
    """
    Metadata (display name, description, access rules, chat disclaimer, roles for later members, Open WebUI mods)
    for a tenant.

    WARNING: This collection is NOT the source of truth for tenant existence.
    Keycloak owns that — the group ``/tenants/<tenant_id>`` is the only authoritative
    signal that a tenant exists. Callers MUST verify existence via
    ``KeycloakAdminService.tenant_exists`` / ``get_tenant_group`` /
    ``filter_existing_tenant_ids`` before acting on a tenant. The methods on this
    class return metadata only; a returned entity does not imply the tenant still
    exists in Keycloak (it may be orphaned), and a missing entity does not imply
    the tenant is absent from Keycloak (it may be unconfigured).

    The id is a human-readable slug (e.g. "default") that matches the Keycloak group
    name under /tenants/. The name is a display name for the UI.
    """

    meta = {
        "collection": "tenants",
        "strict": False,
        "indexes": [
            {"fields": ["name"], "unique": True},
        ],
    }

    id = StringField(primary_key=True)
    name = StringField(required=True, unique=True)
    description = StringField(default="")
    access_rules = ListField(StringField(), default=list)
    chat_disclaimer = EmbeddedDocumentField(LocaleStringEntity)
    # The originating LCDM Hub tenant id (numeric), set when a tenant is pushed in from the LCDM Hub.
    # It is what the LCDM MCP expects in its X-LCDM-Tenant header, so exposing it here lets an admin
    # read it off the AI Hub tenant when wiring an McpReactAgent profile. None for non-LCDM tenants.
    lcdm_tenant_id = IntField(null=True)
    # Roles later members of this tenant receive, stored once when the tenant is created. Absent on tenants created
    # before #1708, or while default roles were off or AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES was empty; those
    # keep the deployment-wide AIHUB_USER_SIGNUP_REGULAR_USER_ROLES. default=None, not ListField's [], so "absent"
    # stays distinguishable from an explicit list.
    later_member_roles = ListField(StringField(), default=None)
    openwebui_mods_json = StringField()
    created_at = DateTimeField(default=lambda: datetime.now(UTC))
    updated_at = DateTimeField(default=lambda: datetime.now(UTC))

    @classmethod
    @trace_fn
    def get_metadata_by_tenant_id(cls, tenant_id: str) -> Self | None:
        return cls.objects(id=tenant_id).first()

    @classmethod
    @trace_fn
    def snapshot_tenant_metadata(cls, tenant_id: str) -> dict[str, Any] | None:
        """Keep all persisted fields, including those outside the schema, for a lossless deletion rollback."""
        return deepcopy(cls._get_collection().find_one({"_id": tenant_id}))

    @classmethod
    @trace_fn
    def restore_tenant_metadata(cls, snapshot: dict[str, Any]) -> Self:
        """Restore the raw snapshot without overwriting a concurrent recreation, then notify access subscribers."""
        cls._get_collection().insert_one(deepcopy(snapshot))
        tenant = cls._from_son(deepcopy(snapshot))
        signals.post_save.send(cls, document=tenant, created=True)
        return tenant

    @classmethod
    @trace_fn
    def get_metadata_by_tenant_name(cls, name: str) -> Self | None:
        return cls.objects(name=name).first()

    @classmethod
    @trace_fn
    def count_tenants(cls) -> int:
        """Returns the number of stored tenant metadata rows. Kept as a dedicated
        method so the last-tenant guard in the tenant-delete flow has a stable,
        mockable seam instead of inlining ``cls.objects.count()``."""
        return cls.objects.count()

    @classmethod
    @trace_fn
    def get_startup_tenant_metadata(cls) -> Self | None:
        """Metadata for the tenant seeded at platform startup, looked up by its
        configured id. There is no database flag — the "startup tenant" is simply
        the one whose id matches ``StartupTenantSettings().ID``."""
        # Deferred: StartupTenantSettings lives under core.infrastructure and
        # importing it at module load time would cycle through settings bootstrap.
        from swiss_ai_hub.core.infrastructure.api.startup_tenant_settings import StartupTenantSettings

        return cls.get_metadata_by_tenant_id(StartupTenantSettings().ID)

    @classmethod
    @trace_fn
    def create_tenant_metadata(
        cls,
        tenant_id: str,
        name: str,
        description: str = "",
        access_rules: list[str] | None = None,
        lcdm_tenant_id: int | None = None,
        chat_disclaimer: LocaleString | None = None,
        later_member_roles: list[str] | None = None,
    ) -> Self:
        """Stores metadata for an existing Keycloak tenant group.

        The caller is responsible for ensuring the Keycloak group exists first —
        this method only touches the metadata collection.
        """
        tenant = cls(
            id=tenant_id,
            name=name,
            description=description,
            access_rules=access_rules or [],
            lcdm_tenant_id=lcdm_tenant_id,
            chat_disclaimer=LocaleStringEntity.from_locale_string(chat_disclaimer) if chat_disclaimer else None,
            later_member_roles=later_member_roles,
        )
        tenant.save()
        return tenant

    @classmethod
    @trace_fn
    def ensure_startup_tenant_metadata_exists(
        cls,
        tenant_id: str,
        name: str,
        description: str = "",
        access_rules: list[str] | None = None,
        later_member_roles: list[str] | None = None,
    ) -> Self:
        """Ensures the startup tenant's metadata row exists. Idempotent.

        Does not create or verify the corresponding Keycloak group.
        """
        existing = cls.get_metadata_by_tenant_id(tenant_id)
        if existing:
            return existing

        try:
            return cls.create_tenant_metadata(
                tenant_id=tenant_id,
                name=name,
                description=description,
                access_rules=access_rules,
                later_member_roles=later_member_roles,
            )
        except NotUniqueError:
            existing = cls.get_metadata_by_tenant_id(tenant_id)
            if existing:
                return existing
            raise

    @classmethod
    @trace_fn
    def update_tenant_metadata(
        cls,
        tenant_id: str,
        name: str | None = None,
        description: str | None = None,
        access_rules: list[str] | None = None,
        lcdm_tenant_id: int | None = None,
        chat_disclaimer: LocaleString | None = None,
    ) -> Self | None:
        """
        Updates stored metadata for an existing tenant. Returns the updated entity or None if no metadata was stored.

        Only provided fields are updated. Pass None to skip updating a field.
        Does NOT verify Keycloak group existence — callers that care should check first.
        """
        tenant = cls.get_metadata_by_tenant_id(tenant_id)
        if not tenant:
            return None

        if name is not None:
            tenant.name = name
        if description is not None:
            tenant.description = description
        if access_rules is not None:
            tenant.access_rules = access_rules
        if lcdm_tenant_id is not None:
            tenant.lcdm_tenant_id = lcdm_tenant_id
        if chat_disclaimer is not None:
            tenant.chat_disclaimer = LocaleStringEntity.from_locale_string(chat_disclaimer)

        tenant.updated_at = datetime.now(UTC)
        tenant.save()
        return tenant

    @classmethod
    @trace_fn
    def replace_openwebui_mods(cls, tenant_id: str, previous: str | None, updated: str) -> bool:
        return cls.objects(id=tenant_id, openwebui_mods_json=previous).update_one(
            set__openwebui_mods_json=updated, set__updated_at=datetime.now(UTC)
        ) == 1

    @classmethod
    @trace_fn
    def grant_access_rule(cls, tenant_id: str, access_rule: str) -> Self:
        """Adds a single access rule to a tenant's ceiling. Idempotent.

        Uses read-modify-write ``.save()`` (not an atomic update) so ``AccessChangeHook``
        post_save signals fire and OpenWebUI access re-syncs. Raises if the tenant has no
        metadata row, so callers can roll back a dependent operation.
        """
        tenant = cls.get_metadata_by_tenant_id(tenant_id)
        if not tenant:
            raise ValueError(f"No tenant metadata for '{tenant_id}'; cannot grant access rule.")

        if access_rule not in tenant.access_rules:
            tenant.access_rules.append(access_rule)
            tenant.updated_at = datetime.now(UTC)
            tenant.save()
        return tenant

    @classmethod
    @trace_fn
    def revoke_access_rule_from_all_tenants(cls, access_rules: list[str]) -> None:
        """Removes the given access rules from every tenant ceiling that holds any of them.

        Uses ``.save()`` per modified row so ``AccessChangeHook`` re-syncs OpenWebUI.
        """
        rules_to_remove = set(access_rules)
        for tenant in cls.objects(access_rules__in=list(rules_to_remove)):
            tenant.access_rules = [rule for rule in tenant.access_rules if rule not in rules_to_remove]
            tenant.updated_at = datetime.now(UTC)
            tenant.save()

    @classmethod
    @trace_fn
    def delete_tenant_metadata(cls, tenant_id: str) -> bool:
        """Atomically deletes the metadata row. Returns True if a row was removed, False otherwise.

        Does NOT cascade to ``RoleEntity`` / ``UserTenantRoleEntity``; call
        ``cascade_delete_tenant_data`` separately once the caller has verified that
        deletion does not violate higher-level invariants (e.g. "at least one tenant
        must remain"). Splitting row-delete from cascade lets the caller undo a
        metadata delete by re-creating the row, which would otherwise be impossible
        once dependent rows are gone.
        """
        return cls.objects(id=tenant_id).delete() > 0

    @classmethod
    @trace_fn
    def cascade_delete_tenant_data(cls, tenant_id: str) -> None:
        """Deletes tenant settings, roles and memberships.

        Must run only after ``delete_tenant_metadata`` has confirmed the row-delete
        does not violate the last-tenant invariant — this cascade is irreversible
        and would block the restore path. Keycloak-side cleanup (``active_tenant_id``
        attribute) is the caller's responsibility.
        """
        # Deferred: RoleEntity / UserTenantRoleEntity import this module at top level.
        from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
        from swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity import UserTenantRoleEntity

        UserTenantRoleEntity.objects(tenant_id=tenant_id).delete()
        RoleEntity.objects(tenant_id=tenant_id).delete()
