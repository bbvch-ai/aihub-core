from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker

from swiss_ai_hub.api.routes.schedule.dto.schedule_scope_agent import ScheduleScopeAgent

_AGENT_RULE_PREFIX = "aihub.user.agent."
_KNOWLEDGE_RULE_PREFIX = "aihub.user.knowledge."
_WHOLE_DATABASE_SUFFIX = ".>"


class ScheduleScope(BaseModel):
    """The agents and knowledge databases a personal schedule's runs are limited to, as the page edits them.

    Stored as access rules in the patterns roles use, the form scoped API tokens take (#2651), so #2653 can apply
    both the same way. Only these two shapes are written, which is what lets the rules be read back here.
    """

    model_config = ConfigDict(extra="forbid")

    agents: Annotated[list[ScheduleScopeAgent], Field(description="Agent profiles the run may reach.")] = []
    knowledge_databases: Annotated[
        list[str], Field(description="Knowledge databases the run may read, every folder in them.")
    ] = []

    def to_rules(self) -> list[str]:
        """The rules, without duplicates and in a stable order, so an unchanged scope compares equal."""
        agent_rules = {AccessChecker.agent_instance_user_rule(a.agent_class, a.agent_id) for a in self.agents}
        knowledge_rules = {
            f"{AccessChecker.knowledge_database_user_rule(database)}{_WHOLE_DATABASE_SUFFIX}"
            for database in self.knowledge_databases
        }
        return sorted(agent_rules) + sorted(knowledge_rules)

    @classmethod
    def from_rules(cls, rules: list[str]) -> Self:
        """The scope these rules describe. A rule of any other shape is left out rather than raised on: only
        `to_rules` writes them, and #2653 reads the same list, so a stray rule must not make a schedule unreadable."""
        agents: list[ScheduleScopeAgent] = []
        databases: list[str] = []
        for rule in rules:
            if rule.startswith(_AGENT_RULE_PREFIX):
                agent_class, _, agent_id = rule.removeprefix(_AGENT_RULE_PREFIX).partition(".")
                if AccessChecker.is_concrete_identifier(agent_class) and AccessChecker.is_concrete_identifier(agent_id):
                    agents.append(ScheduleScopeAgent(agent_class=agent_class, agent_id=agent_id))
            elif rule.startswith(_KNOWLEDGE_RULE_PREFIX) and rule.endswith(_WHOLE_DATABASE_SUFFIX):
                database = rule.removeprefix(_KNOWLEDGE_RULE_PREFIX).removesuffix(_WHOLE_DATABASE_SUFFIX)
                if AccessChecker.is_concrete_identifier(database):
                    databases.append(database)
        return cls(agents=agents, knowledge_databases=databases)

    def with_agent(self, agent_class: str, agent_id: str) -> Self:
        """The scope with the schedule's own target in it: a run limited to a scope that excludes the agent it
        starts could not run at all."""
        target = ScheduleScopeAgent(agent_class=agent_class, agent_id=agent_id)
        if target in self.agents:
            return self
        return self.model_copy(update={"agents": [*self.agents, target]})

    def outside_access_of(self, access_checker: AccessChecker) -> list[str]:
        """The entries the owner may not use themselves; a scope only narrows the owner's access, never widens it."""
        refused = [
            f"{agent.agent_class}/{agent.agent_id}"
            for agent in self.agents
            if not AccessChecker.is_concrete_identifier(agent.agent_class)
            or not AccessChecker.is_concrete_identifier(agent.agent_id)
            or not access_checker.has_access_to_agent(agent.agent_class, agent.agent_id)
        ]
        refused += [
            database
            for database in self.knowledge_databases
            if not AccessChecker.is_concrete_identifier(database)
            # The scope stores `<db>.>`, so a rule naming one namespace must not let it through.
            or not access_checker.has_access_to_all_knowledge_namespaces(database)
        ]
        return refused
