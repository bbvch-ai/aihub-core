import secrets

from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.access.access_level import AccessLevel
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

# A subject holding every rule, so the probe answers what the ceiling alone allows.
_EVERY_RULE = ["aihub.admin.>", "aihub.user.>"]


class DefaultTenantAgentGrant:
    """The access rules that let a new tenant reach its default Universal Agent assistant.

    The id is chosen when the tenant is created and the rules are written then, before the profile exists, because
    the tenant and role editors save the whole rule list they loaded: rules added later would be lost to a form opened
    in between. The saves fire ``AccessChangeHook``, so they must run on the event loop, never in a worker thread.
    """

    AGENT_CLASS = "UniversalAgent"
    TEMPLATE_ID = "general-assistant"
    ROLE_NAME = "AIHubTenantUser"

    @staticmethod
    def ceiling_level(ceiling: list[str]) -> AccessLevel:
        """The level the ceiling grants the Universal Agent blueprint itself; DENIED means no default assistant.

        A rule naming only an instance of the class does not count: it is one token longer than the class root.
        """
        checker = AccessChecker(user_access_rules=_EVERY_RULE, tenant_access_rules=ceiling)
        return checker.access_level(f"{AccessChecker.USER_PREFIX}agent.{DefaultTenantAgentGrant.AGENT_CLASS}")

    @staticmethod
    def new_agent_id() -> str:
        """Random rather than derived from the tenant: a tenant deleted and created again under the same id must not
        inherit the old tenant's rules for its assistant."""
        return f"{DefaultTenantAgentGrant.TEMPLATE_ID}-{secrets.token_hex(6)}"

    @staticmethod
    def ceiling_with_instance(ceiling: list[str], level: AccessLevel, agent_id: str) -> list[str]:
        """The ceiling plus the instance rule at the blueprint's level, unless the ceiling already reaches the instance
        at that level. The class root alone does not: it covers creating profiles, not using one."""
        if DefaultTenantAgentGrant._instance_level(ceiling, agent_id).value >= level.value:
            return list(ceiling)
        return [*ceiling, DefaultTenantAgentGrant._instance_rule(level, agent_id)]

    @staticmethod
    def ensure_ceiling_rule(tenant_id: str, agent_id: str) -> bool:
        """Re-adds the instance rule when an admin removed it while the blueprint is still granted. Returns False when
        the ceiling no longer grants the blueprint, which means the tenant should get no default assistant."""
        tenant = TenantMetadataEntity.get_metadata_by_tenant_id(tenant_id)
        if tenant is None:
            return False
        if DefaultTenantAgentGrant._instance_level(tenant.access_rules, agent_id) != AccessLevel.ACCESS_DENIED:
            return True
        level = DefaultTenantAgentGrant.ceiling_level(tenant.access_rules)
        if level == AccessLevel.ACCESS_DENIED:
            return False
        TenantMetadataEntity.grant_access_rule(tenant_id, DefaultTenantAgentGrant._instance_rule(level, agent_id))
        return True

    @staticmethod
    def ensure_role_rule(tenant_id: str, agent_id: str) -> bool:
        """Lets the tenant's demo role use the assistant. Returns False when the tenant has no such role."""
        return RoleEntity.grant_access_rule(
            DefaultTenantAgentGrant.ROLE_NAME,
            tenant_id,
            AccessChecker.agent_instance_user_rule(DefaultTenantAgentGrant.AGENT_CLASS, agent_id),
        )

    @staticmethod
    def _instance_level(ceiling: list[str], agent_id: str) -> AccessLevel:
        checker = AccessChecker(user_access_rules=_EVERY_RULE, tenant_access_rules=ceiling)
        return checker.access_level_for_agent(DefaultTenantAgentGrant.AGENT_CLASS, agent_id)

    @staticmethod
    def _instance_rule(level: AccessLevel, agent_id: str) -> str:
        if level == AccessLevel.ACCESS_ADMIN:
            return AccessChecker.agent_instance_admin_rule(DefaultTenantAgentGrant.AGENT_CLASS, agent_id)
        return AccessChecker.agent_instance_user_rule(DefaultTenantAgentGrant.AGENT_CLASS, agent_id)
