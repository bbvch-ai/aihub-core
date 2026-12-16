"""A personal schedule's scope as stored rules, and the identity its runs are checked as (#2656).

The rule format is a contract: #2653 will read the same list to limit a run, so what `to_rules` writes and what
`from_rules` accepts are pinned here rather than only through the API.
"""

from unittest.mock import patch

import pytest
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.testing.auth_utils import fake_user

from swiss_ai_hub.api.routes.schedule.dto.schedule_scope import ScheduleScope
from swiss_ai_hub.api.routes.schedule.dto.schedule_scope_agent import ScheduleScopeAgent
from swiss_ai_hub.api.routes.schedule.schedule_access import ScheduleAccess

_CHAT = ScheduleScopeAgent(agent_class="ChatAgent", agent_id="chat")
_RAG = ScheduleScopeAgent(agent_class="RAGAgent", agent_id="docs")


class TestToRules:
    def test_agents_and_whole_databases_in_the_patterns_roles_use(self) -> None:
        scope = ScheduleScope(agents=[_CHAT], knowledge_databases=["tickets"])

        assert scope.to_rules() == ["aihub.user.agent.ChatAgent.chat", "aihub.user.knowledge.tickets.>"]

    def test_a_database_always_takes_every_folder_in_it(self) -> None:
        assert ScheduleScope(knowledge_databases=["hr"]).to_rules() == ["aihub.user.knowledge.hr.>"]

    def test_duplicates_are_written_once(self) -> None:
        scope = ScheduleScope(agents=[_CHAT, _CHAT], knowledge_databases=["hr", "hr"])

        assert scope.to_rules() == ["aihub.user.agent.ChatAgent.chat", "aihub.user.knowledge.hr.>"]

    def test_the_order_is_stable_so_an_unchanged_scope_compares_equal(self) -> None:
        """Agents first, then databases, each sorted, whatever order the page sent them in."""
        one = ScheduleScope(agents=[_RAG, _CHAT], knowledge_databases=["tickets", "hr"])
        other = ScheduleScope(agents=[_CHAT, _RAG], knowledge_databases=["hr", "tickets"])

        assert (
            one.to_rules()
            == other.to_rules()
            == [
                "aihub.user.agent.ChatAgent.chat",
                "aihub.user.agent.RAGAgent.docs",
                "aihub.user.knowledge.hr.>",
                "aihub.user.knowledge.tickets.>",
            ]
        )

    def test_an_empty_scope_writes_no_rules(self) -> None:
        assert ScheduleScope().to_rules() == []


class TestFromRules:
    def test_reads_back_what_to_rules_wrote(self) -> None:
        scope = ScheduleScope(agents=[_CHAT, _RAG], knowledge_databases=["hr", "tickets"])

        assert ScheduleScope.from_rules(scope.to_rules()) == scope

    @pytest.mark.parametrize(
        "rule",
        [
            "aihub.user.service.schedule",
            "aihub.admin.agent.ChatAgent.chat",
            "aihub.user.model.text-generation.gpt",
            "aihub.user.knowledge.hr.payroll",
        ],
        ids=["service rule", "admin rule", "model rule", "one folder without the whole-database suffix"],
    )
    def test_a_rule_of_another_kind_is_left_out(self, rule: str) -> None:
        assert ScheduleScope.from_rules([rule, "aihub.user.agent.ChatAgent.chat"]) == ScheduleScope(agents=[_CHAT])

    @pytest.mark.parametrize(
        "rule",
        [
            "aihub.user.agent.ChatAgent",
            "aihub.user.agent.ChatAgent.>",
            "aihub.user.agent..chat",
            "aihub.user.agent.ChatAgent.chat.extra",
            "aihub.user.knowledge.>",
            "aihub.user.knowledge.hr.payroll.>",
        ],
        ids=[
            "agent rule without an id",
            "every profile of a class",
            "agent rule without a class",
            "agent id with a dot",
            "every database",
            "one folder of a database",
        ],
    )
    def test_a_malformed_or_wildcard_rule_is_left_out_rather_than_raised_on(self, rule: str) -> None:
        """Only `to_rules` writes these, but #2653 reads the same list: one stray rule must not make a schedule
        unreadable, nor widen what its runs may reach."""
        assert ScheduleScope.from_rules([rule]) == ScheduleScope()

    def test_no_rules_read_as_an_empty_scope(self) -> None:
        assert ScheduleScope.from_rules([]) == ScheduleScope()


class TestTheRunOwner:
    @pytest.mark.parametrize(
        "flags",
        [{"is_sys_admin": True}, {"openwebui_sys_admin": True}, {"is_sys_admin": True, "openwebui_sys_admin": True}],
        ids=["sysadmin", "sysadmin via Open WebUI", "both"],
    )
    def test_never_carries_either_sysadmin_flag(self, flags: dict[str, bool]) -> None:
        """A personal run never gets the bypass, so a save is checked as the run will be."""
        user = fake_user().model_copy(update=flags)
        with patch.object(AccessChecker, "from_user"):
            owner = ScheduleAccess(user).as_run_owner()

        assert owner.is_sys_admin is False
        assert owner.openwebui_sys_admin is False

    def test_keeps_everything_else_of_the_caller(self) -> None:
        user = fake_user(is_sys_admin=True)
        with patch.object(AccessChecker, "from_user"):
            owner = ScheduleAccess(user).as_run_owner()

        assert owner.model_dump(exclude={"is_sys_admin", "openwebui_sys_admin"}) == user.model_dump(
            exclude={"is_sys_admin", "openwebui_sys_admin"}
        )
