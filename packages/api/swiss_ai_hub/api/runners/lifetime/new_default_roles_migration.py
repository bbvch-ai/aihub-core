from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

from swiss_ai_hub.api.runners.lifetime.default_role_definition import DefaultRoleDefinition


class NewDefaultRolesMigration:
    """Creates default roles a release added in every tenant that does not have them yet.

    Seeding reaches only the startup tenant and tenants sysadmin-api provisions; a role that exists under the name is
    left exactly as stored, whoever created it.
    """

    @staticmethod
    def run(definitions: list[DefaultRoleDefinition]) -> list[str]:
        """Creates each definition where its tenant lacks it; returns what it created."""
        created: list[str] = []
        for tenant in TenantMetadataEntity.objects():
            tenant_id = str(tenant.id)
            for definition in definitions:
                if RoleEntity.tenant_role_exists(definition.name, tenant_id):
                    continue
                RoleEntity.create_tenant_role(
                    name=definition.name,
                    description=definition.description,
                    access_rules=list(definition.access_rules),
                    tenant_id=tenant_id,
                )
                created.append(f"role {definition.name} ({tenant_id})")
        return created
