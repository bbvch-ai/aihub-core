from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity


class AgentAdminScheduleRuleMigration:
    """Adds ``aihub.admin.service.schedule`` to every ``AIHubAgentAdmin`` role still exactly as seeded before #2655.

    Seeding never edits a stored role, so without this every agent admin of an existing tenant would be refused the
    Schedules page. This runs on every start, so only a role still holding exactly the old seeded rule is touched: any
    other set was edited by an admin, who may have narrowed the role on purpose (aihub-core-private#401).

    One edit cannot be told apart from the seeded state: removing the rule from a role that was otherwise left alone.
    That role gets the rule back at every start until this migration is deleted, which is why it is meant to live for
    one release only.
    """

    ROLE_NAME = "AIHubAgentAdmin"
    RULE = AccessChecker.service_admin_rule("schedule")
    SEEDED_BEFORE_RULE = frozenset({f"{AccessChecker.ADMIN_PREFIX}agent.>"})

    @staticmethod
    def run() -> list[str]:
        """Adds the rule to the roles still as seeded before it existed; returns the roles it rewrote."""
        migrated: list[str] = []
        for role in RoleEntity.objects(name=AgentAdminScheduleRuleMigration.ROLE_NAME):
            if set(role.access_rules) == AgentAdminScheduleRuleMigration.SEEDED_BEFORE_RULE:
                role.access_rules = [*role.access_rules, AgentAdminScheduleRuleMigration.RULE]
                role.save()
                migrated.append(f"role {role.name} ({role.tenant_id})")
        return migrated
