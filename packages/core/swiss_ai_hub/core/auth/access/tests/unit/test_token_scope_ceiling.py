"""An API token's scope is a third ceiling: it can only lower what the owner's roles and the tenant already allow."""

import pytest

from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.access.access_level import AccessLevel
from swiss_ai_hub.core.auth.identity.tenant_identity import TenantIdentity
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity

FULL_ACCESS = ["aihub.admin.>"]
OWNER_RULES = ["aihub.admin.>"]
TENANT_RULES = ["aihub.admin.>"]
HR_BOT_SCOPE = ["aihub.user.service.agent", "aihub.user.agent.RAGAgent.hr-bot"]
POLICIES_SCOPE = ["aihub.user.service.knowledge", "aihub.user.knowledge.policies.>"]

PERMISSIONS = [
    "aihub.user.service.agent",
    "aihub.admin.service.agent",
    "aihub.user.agent.RAGAgent.hr-bot",
    "aihub.admin.agent.RAGAgent.hr-bot",
    "aihub.user.knowledge.policies.handbook",
    "aihub.user.model.chat.gpt",
    "aihub.user.?>",
    "aihub.admin.?>",
    "aihub.user.agent.RAGAgent.?*",
]


def _checker(scope: list[str] | None, owner_rules: list[str] = OWNER_RULES) -> AccessChecker:
    return AccessChecker(owner_rules, tenant_access_rules=TENANT_RULES, scope_access_rules=scope)


class TestScopeAsThirdCeiling:
    @pytest.mark.parametrize("permission", PERMISSIONS)
    def test_full_access_scope_changes_nothing(self, permission: str) -> None:
        assert _checker(FULL_ACCESS).access_level(permission) == _checker(None).access_level(permission)

    @pytest.mark.parametrize("permission", PERMISSIONS)
    def test_no_scope_leaves_the_two_tiers_alone(self, permission: str) -> None:
        two_tiers = AccessChecker(OWNER_RULES, tenant_access_rules=TENANT_RULES)

        assert _checker(None).access_level(permission) == two_tiers.access_level(permission)

    def test_a_user_scope_caps_an_admin_owner_at_user_access(self) -> None:
        checker = _checker(["aihub.user.>"])

        assert checker.access_level("aihub.user.agent.RAGAgent.hr-bot") == AccessLevel.ACCESS_USER
        assert checker.access_level("aihub.admin.agent.RAGAgent.hr-bot") == AccessLevel.ACCESS_DENIED
        assert checker.access_level_for_service("agent") == AccessLevel.ACCESS_USER

    def test_an_agent_scope_reaches_that_agent_only(self) -> None:
        checker = _checker(HR_BOT_SCOPE)

        assert checker.has_access_to_service("agent")
        assert checker.has_access_to_agent("RAGAgent", "hr-bot")
        assert not checker.has_access_to_agent("RAGAgent", "finance-bot")
        assert not checker.has_access_to_service("knowledge")
        assert not checker.has_access_to_model("chat", "gpt")

    def test_a_knowledge_scope_reaches_that_database_only(self) -> None:
        checker = _checker(POLICIES_SCOPE)

        assert checker.has_access_to_service("knowledge")
        assert checker.has_access_to_knowledge_namespace("policies", "handbook")
        assert not checker.has_access_to_knowledge_namespace("payroll", "salaries")
        assert not checker.has_access_to_service("agent")

    def test_a_scope_never_widens_what_the_owner_holds(self) -> None:
        owner_rules = ["aihub.user.service.agent", "aihub.user.agent.RAGAgent.hr-bot"]

        checker = _checker(FULL_ACCESS, owner_rules=owner_rules)

        assert checker.access_level("aihub.admin.agent.RAGAgent.hr-bot") == AccessLevel.ACCESS_DENIED
        assert checker.access_level_for_agent("RAGAgent", "hr-bot") == AccessLevel.ACCESS_USER
        assert not checker.has_access_to_agent("RAGAgent", "finance-bot")

    def test_a_scope_never_widens_what_the_tenant_offers(self) -> None:
        checker = AccessChecker(
            OWNER_RULES, tenant_access_rules=["aihub.user.agent.RAGAgent.hr-bot"], scope_access_rules=FULL_ACCESS
        )

        assert checker.access_level_for_agent("RAGAgent", "hr-bot") == AccessLevel.ACCESS_USER
        assert not checker.has_access_to_agent("RAGAgent", "finance-bot")

    def test_implicit_templates_need_a_match_in_the_scope_too(self) -> None:
        checker = _checker(HR_BOT_SCOPE)

        assert checker.has_access("aihub.user.?>")
        assert checker.has_access("aihub.user.agent.RAGAgent.?*")
        assert not checker.has_access("aihub.user.agent.EmailAgent.?*")
        assert not checker.has_access("aihub.admin.?>")

    def test_an_empty_scope_reaches_nothing(self) -> None:
        checker = _checker([])

        assert all(checker.access_level(permission) == AccessLevel.ACCESS_DENIED for permission in PERMISSIONS)

    def test_a_malformed_scope_rule_grants_nothing(self) -> None:
        checker = _checker(["not-a-rule", "aihub.user.>.agent"])

        assert all(checker.access_level(permission) == AccessLevel.ACCESS_DENIED for permission in PERMISSIONS)


class TestScopePermits:
    def test_no_scope_permits_everything(self) -> None:
        assert AccessChecker.scope_permits(None, "aihub.admin.service.sysadmin")

    def test_a_scope_permits_only_what_its_rules_match(self) -> None:
        assert AccessChecker.scope_permits(HR_BOT_SCOPE, "aihub.user.service.agent")
        assert not AccessChecker.scope_permits(HR_BOT_SCOPE, "aihub.user.service.incident")
        assert not AccessChecker.scope_permits(HR_BOT_SCOPE, "aihub.admin.service.agent")

    def test_an_agent_outside_the_scope_is_refused(self) -> None:
        assert AccessChecker.scope_permits_agent(HR_BOT_SCOPE, "RAGAgent", "hr-bot")
        assert not AccessChecker.scope_permits_agent(HR_BOT_SCOPE, "RAGAgent", "finance-bot")

    def test_an_agent_id_that_forms_no_rule_is_refused_under_a_scope_and_allowed_without_one(self) -> None:
        assert not AccessChecker.scope_permits_agent(FULL_ACCESS, "RAGAgent", "hr.bot")
        assert AccessChecker.scope_permits_agent(None, "RAGAgent", "hr.bot")

    def test_a_thread_is_within_scope_only_when_all_its_agents_are(self) -> None:
        assert AccessChecker.scope_permits_agents(HR_BOT_SCOPE, [("RAGAgent", "hr-bot")])
        assert not AccessChecker.scope_permits_agents(HR_BOT_SCOPE, [("RAGAgent", "hr-bot"), ("RAGAgent", "finance")])
        assert AccessChecker.scope_permits_agents(HR_BOT_SCOPE, [])

    def test_the_permitted_agents_are_the_distinct_ones_the_scope_reaches(self) -> None:
        agents = [("RAGAgent", "hr-bot"), ("RAGAgent", "finance"), ("RAGAgent", "hr-bot"), ("RAGAgent", "hr.bot")]

        assert AccessChecker.scope_permitted_agents(HR_BOT_SCOPE, agents) == {("RAGAgent", "hr-bot")}
        assert AccessChecker.scope_permitted_agents(None, agents) == set(agents)
        assert AccessChecker.scope_permitted_agents([], agents) == set()

    def test_the_permitted_agents_are_checked_by_one_checker(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A listing meets the same few agents across all of an owner's threads; the scope is validated once."""
        built = []
        original_init = AccessChecker.__init__

        def counting_init(checker: AccessChecker, *args: object, **kwargs: object) -> None:
            built.append(checker)
            original_init(checker, *args, **kwargs)

        monkeypatch.setattr(AccessChecker, "__init__", counting_init)

        AccessChecker.scope_permitted_agents(HR_BOT_SCOPE, [("RAGAgent", f"bot-{i % 3}") for i in range(30)])

        assert len(built) == 1

    @pytest.mark.parametrize(
        ("scope", "expected"),
        [
            (None, True),
            (FULL_ACCESS, True),
            (["aihub.user.>"], True),
            (["aihub.user.agent.>"], True),
            (["aihub.user.agent.RAGAgent.*"], False),
            (HR_BOT_SCOPE, False),
            ([], False),
        ],
    )
    def test_every_agent_is_reached_only_by_a_wildcard_over_all_of_them(
        self, scope: list[str] | None, expected: bool
    ) -> None:
        assert AccessChecker.scope_permits_every_agent(scope) is expected


class TestScopeGrantsFullAccess:
    """Only a credential limited by nothing beyond its owner may mint, so a narrow token cannot widen itself."""

    @pytest.mark.parametrize(
        ("scope", "expected"),
        [
            (None, True),
            (FULL_ACCESS, True),
            ([*HR_BOT_SCOPE, "aihub.admin.>"], True),
            (["aihub.user.>"], False),
            (["aihub.admin.agent.>"], False),
            (HR_BOT_SCOPE, False),
            ([], False),
        ],
    )
    def test_only_no_scope_or_one_holding_the_full_access_rule_grants_full_access(
        self, scope: list[str] | None, expected: bool
    ) -> None:
        assert AccessChecker.scope_grants_full_access(scope) is expected


class TestScopeOnTheIdentity:
    @pytest.fixture(autouse=True)
    def owner_roles(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            RoleEntity, "get_access_rules_for_roles", staticmethod(lambda role_names, tenant_id: set(OWNER_RULES))
        )

    @staticmethod
    def _user(token_scope: list[str] | None, tenant: TenantIdentity | None) -> UserIdentity:
        return UserIdentity(
            id="user-1",
            name="Alice",
            email="alice@example.com",
            roles=["Admin"],
            acting_within_tenant=tenant,
            token_scope=token_scope,
        )

    def test_from_user_applies_the_token_scope(self) -> None:
        tenant = TenantIdentity(id="tenant-1", name="acme", access_rules=TENANT_RULES)

        checker = AccessChecker.from_user(self._user(HR_BOT_SCOPE, tenant))

        assert checker.has_access_to_agent("RAGAgent", "hr-bot")
        assert not checker.has_access_to_agent("RAGAgent", "finance-bot")

    def test_from_user_without_a_scope_keeps_the_owner_access(self) -> None:
        tenant = TenantIdentity(id="tenant-1", name="acme", access_rules=TENANT_RULES)

        checker = AccessChecker.from_user(self._user(None, tenant))

        assert checker.access_level_for_agent("RAGAgent", "finance-bot") == AccessLevel.ACCESS_ADMIN

    def test_from_user_keeps_the_scope_without_a_tenant(self) -> None:
        checker = AccessChecker.from_user(self._user(HR_BOT_SCOPE, tenant=None))

        assert checker.scope_valid_access_rules == set(HR_BOT_SCOPE)

    def test_the_scope_survives_the_round_trip_into_a_run(self) -> None:
        """A run rebuilds its user from the start event's JSON, so the scope must come back out of it."""
        tenant = TenantIdentity(id="tenant-1", name="acme", access_rules=TENANT_RULES)

        restored = UserIdentity.model_validate_json(self._user(HR_BOT_SCOPE, tenant).model_dump_json())
        checker = AccessChecker.from_user(restored)

        assert restored.token_scope == HR_BOT_SCOPE
        assert not checker.has_access_to_agent("RAGAgent", "finance-bot")

    def test_an_identity_without_a_scope_serializes_none(self) -> None:
        assert self._user(None, tenant=None).model_dump(mode="json")["token_scope"] is None


class TestScopeOnly:
    """Retrieval a profile does not restrict to the user consults no rules, so the scope alone must narrow it."""

    def test_without_a_scope_there_is_nothing_to_narrow_by(self) -> None:
        assert _checker(None).scope_only() is None

    def test_the_scope_alone_decides_whatever_the_owner_holds(self) -> None:
        owner_without_access = _checker(POLICIES_SCOPE, owner_rules=[])

        scope_only = owner_without_access.scope_only()

        assert not owner_without_access.has_access_to_knowledge_namespace("policies", "handbook")
        assert scope_only.has_access_to_knowledge_namespace("policies", "handbook")
        assert not scope_only.has_access_to_knowledge_namespace("finance", "reports")

    def test_it_carries_no_sysadmin_bypass(self) -> None:
        checker = AccessChecker([], tenant_access_rules=[], is_sys_admin=True, scope_access_rules=POLICIES_SCOPE)

        assert not checker.scope_only().has_access_to_knowledge_namespace("finance", "reports")
