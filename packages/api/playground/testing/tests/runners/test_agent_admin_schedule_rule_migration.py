"""The startup migration that gives agent admin roles seeded before the Schedules page its schedule rule (#2655)."""

from unittest.mock import Mock, patch

from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity

from swiss_ai_hub.api.runners.lifetime.agent_admin_schedule_rule_migration import AgentAdminScheduleRuleMigration

_SEEDED_BEFORE_RULE = ["aihub.admin.agent.>"]
_RULE = "aihub.admin.service.schedule"


def _role(tenant_id: str, *rules: str) -> Mock:
    role = Mock()
    role.name = "AIHubAgentAdmin"
    role.tenant_id = tenant_id
    role.access_rules = list(rules)
    return role


def _run(*roles: Mock) -> list[str]:
    with patch.object(RoleEntity, "objects", return_value=list(roles)) as objects:
        migrated = AgentAdminScheduleRuleMigration.run()
    objects.assert_called_once_with(name="AIHubAgentAdmin")
    return migrated


def test_adds_the_rule_to_roles_still_as_seeded_in_every_tenant():
    """Without it every agent admin of an upgraded tenant is refused the Schedules page."""
    startup = _role("default", *_SEEDED_BEFORE_RULE)
    other = _role("acme", *_SEEDED_BEFORE_RULE)

    migrated = _run(startup, other)

    assert startup.access_rules == [*_SEEDED_BEFORE_RULE, _RULE]
    assert other.access_rules == [*_SEEDED_BEFORE_RULE, _RULE]
    startup.save.assert_called_once()
    other.save.assert_called_once()
    assert migrated == ["role AIHubAgentAdmin (default)", "role AIHubAgentAdmin (acme)"]


def test_leaves_a_role_an_admin_edited_alone():
    """Any other set was edited on purpose, possibly to narrow the role."""
    narrowed = _role("default", "aihub.admin.agent.RAGAgent")
    widened = _role("acme", *_SEEDED_BEFORE_RULE, "aihub.admin.knowledge.>")

    assert _run(narrowed, widened) == []
    narrowed.save.assert_not_called()
    widened.save.assert_not_called()


def test_is_a_no_op_on_the_next_start():
    """Every replica runs it on every start."""
    already = _role("default", *_SEEDED_BEFORE_RULE, _RULE)

    assert _run(already) == []
    already.save.assert_not_called()
