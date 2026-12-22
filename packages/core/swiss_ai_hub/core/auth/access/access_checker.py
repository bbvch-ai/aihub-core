import re
from collections.abc import Callable, Iterable
from typing import Self

from swiss_ai_hub.core.auth.access.access_level import AccessLevel
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.auth.realm_roles import SYS_ADMIN_OPENWEBUI_ACCESS_RULES
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity

_ADMIN_PREFIX = "aihub.admin."
_USER_PREFIX = "aihub.user."
_IDENTIFIER_SEGMENT = re.compile(r"[a-zA-Z0-9\-\_]+")
_EVERY_AGENT_INSTANCE = f"{_USER_PREFIX}agent.*.*"


class AccessChecker:
    """
    Performs authorization checks based on tenant and user hierarchical access rules.

    CRITICAL: Access is checked in TWO stages, THREE when the credential has a scope:
    1. TENANT access check (first) - The tenant must have access to the resource
    2. USER access check (second) - The user must have access within that tenant
    3. SCOPE access check (only for a scoped API token) - The token must have been limited to include it

    The result is the lowest level of the stages. If the tenant doesn't have access, the user is denied regardless of
    their personal permissions, so tenant-level access controls are always enforced; a scope can only narrow further.

    This class supports two types of checks:
    1.  Direct Check: Verifies if a user can access a specific, concrete resource.
        - User Access Rule: `aihub.user.agent.class_a.*`
        - Permission Template: `aihub.user.agent.class_a.id_123` -> Match!

    2.  Implicit Check: Verifies if a user has *any* access rule that fits a general pattern.
        This uses the '?*' or '?>' wildcards in the permission template.
        - User Access Rule: `aihub.user.agent.class_a.*`
        - Permission Template: `aihub.user.agent.class_a.?*` -> Match!
        - Permission Template: `aihub.user.agent.?>` -> Match!
        A '?>' asks "any access at or below this node", so a rule naming exactly that node also matches:
        - User Access Rule: `aihub.user.knowledge.db_a`
        - Permission Template: `aihub.user.knowledge.db_a.?>` -> Match!
        A literal '*' in a template asks for *every* child: only a rule holding a wildcard there satisfies it.
        - User Access Rule: `aihub.user.knowledge.db_a.reports`
        - Permission Template: `aihub.user.knowledge.db_a.*` -> No match (one namespace is not all of them)
        - User Access Rule: `aihub.user.knowledge.db_a.>`
        - Permission Template: `aihub.user.knowledge.db_a.*` -> Match!

    3.  Admin Check: aihub.admin are automatically also aihub.user. To differentiate whether a user accessing an
        endpoint has user or admin privilege, we use AccessLevel.ACCESS_ADMIN or AccessLevel.ACCESS_USER.
        Note that an admin accessing an endpoint requiring user privileges will still enter the endpoint
        with AccessLevel.ACCESS_ADMIN
        - User Access Rule: `aihub.admin.agent.class_a.*`
        - Permission Template: `aihub.user.agent.class_a.?*` -> Match, user will enter with AccessLevel.ACCESS_ADMIN
    """

    # Public aliases of the permission-template prefixes, so callers building or recognizing
    # rules (e.g. the access-capability catalog) reuse the grammar instead of restating literals.
    USER_PREFIX = _USER_PREFIX
    ADMIN_PREFIX = _ADMIN_PREFIX
    # The scope of an API token limited by nothing beyond its owner's roles and tenant.
    FULL_ACCESS_RULE = f"{_ADMIN_PREFIX}>"

    def __init__(
        self,
        user_access_rules: list[str],
        tenant_access_rules: list[str],
        is_sys_admin: bool = False,
        scope_access_rules: list[str] | None = None,
    ):
        # Sysadmin short-circuit — the ``AIHubSysAdmin`` realm role grants implicit
        # admin access to every resource in every tenant. This sidesteps the normal
        # tenant/user rule evaluation entirely.
        self.is_sys_admin = is_sys_admin

        # User access rules
        self.user_valid_access_rules = self._get_validated_access_rules(user_access_rules)
        self.user_admin_access_rules = {r for r in self.user_valid_access_rules if r.startswith(_ADMIN_PREFIX)}
        self.user_user_access_rules = {r for r in self.user_valid_access_rules if r.startswith(_USER_PREFIX)}

        # Tenant access rules (required - if empty, user has no access to anything)
        self.tenant_valid_access_rules = self._get_validated_access_rules(tenant_access_rules)
        self.tenant_admin_access_rules = {r for r in self.tenant_valid_access_rules if r.startswith(_ADMIN_PREFIX)}
        self.tenant_user_access_rules = {r for r in self.tenant_valid_access_rules if r.startswith(_USER_PREFIX)}

        # Scope access rules (None - the credential is not limited beyond the tenant and the user)
        self.scope_valid_access_rules = (
            None if scope_access_rules is None else self._get_validated_access_rules(scope_access_rules)
        )

    @property
    def access_rules(self):
        return self.user_valid_access_rules

    @classmethod
    def from_user(cls, user: UserIdentity):
        """
        Creates an AccessChecker from a UserIdentity.

        Extracts both user roles and tenant access rules from the UserIdentity,
        which already contains the tenant context via acting_within_tenant.

        The user's roles are already resolved for the tenant they're acting within,
        and the tenant's access rules are embedded in the TenantIdentity.

        IMPORTANT: Enforces tenant-level restrictions - tenant access rules act as a ceiling.
        Sysadmins bypass both tiers — the ``AIHubSysAdmin`` realm role grants implicit
        admin access across every tenant and every resource. No ``UserTenantRoleEntity``
        rows are required and no tenant context is needed. A sysadmin arriving through
        OpenWebUI (``openwebui_sys_admin``) gets no bypass, only user access under the ceiling.
        An API token's scope (``token_scope``) is the third ceiling.
        """
        if user.acting_within_tenant is None:
            return cls(
                user_access_rules=[],
                tenant_access_rules=[],
                is_sys_admin=user.is_sys_admin,
                scope_access_rules=user.token_scope,
            )

        # User roles are already resolved for the acting tenant
        user_access_rules = RoleEntity.get_access_rules_for_roles(user.roles, tenant_id=user.acting_within_tenant.id)
        if user.openwebui_sys_admin:
            user_access_rules = {*user_access_rules, *SYS_ADMIN_OPENWEBUI_ACCESS_RULES}

        # Tenant access rules come from the embedded TenantIdentity
        tenant_access_rules = user.acting_within_tenant.access_rules

        return cls(
            user_access_rules=list(user_access_rules),
            tenant_access_rules=tenant_access_rules,
            is_sys_admin=user.is_sys_admin,
            scope_access_rules=user.token_scope,
        )

    @classmethod
    def scope_permits(cls, scope_access_rules: list[str] | None, permission_template: str) -> bool:
        """Whether a credential's scope alone lets a permission through, for checks that consult no tenant or role
        rules, such as routes open to anyone signed in. No scope permits everything."""
        if scope_access_rules is None:
            return True
        return cls._of_scope(scope_access_rules).has_access(permission_template)

    def scope_only(self) -> Self | None:
        """A checker holding this one's scope alone, or None without a scope. For a step that otherwise consults no
        rules, such as retrieval from a profile not restricted to the user's access: the scope still limits it."""
        if self.scope_valid_access_rules is None:
            return None
        return self._of_scope(list(self.scope_valid_access_rules))

    @classmethod
    def _of_scope(cls, scope_access_rules: list[str]) -> Self:
        """The scope standing in for the tenant and the user tiers, so it alone decides."""
        return cls(user_access_rules=scope_access_rules, tenant_access_rules=scope_access_rules)

    @classmethod
    def scope_permits_agent(cls, scope_access_rules: list[str] | None, agent_class: str, agent_id: str) -> bool:
        """``scope_permits`` for one agent instance. An id that forms no rule is refused under a scope rather than
        raising, because callers check agents named by stored threads and NATS subjects, not by the route."""
        return (agent_class, agent_id) in cls.scope_permitted_agents(scope_access_rules, [(agent_class, agent_id)])

    @classmethod
    def scope_permits_agents(cls, scope_access_rules: list[str] | None, agents: Iterable[tuple[str, str]]) -> bool:
        """Whether a scope reaches every given ``(agent_class, agent_id)``. A thread lies within a token's scope only
        when all its agents do, since reading it shows what each of them said."""
        distinct = set(agents)
        return cls.scope_permitted_agents(scope_access_rules, distinct) == distinct

    @classmethod
    def scope_permitted_agents(
        cls, scope_access_rules: list[str] | None, agents: Iterable[tuple[str, str]]
    ) -> set[tuple[str, str]]:
        """The distinct ``(agent_class, agent_id)`` a scope reaches, each checked once by a single checker: a thread
        listing meets the same few agents across all of an owner's threads."""
        distinct = set(agents)
        if scope_access_rules is None:
            return distinct
        checker = cls._of_scope(scope_access_rules)
        return {
            (agent_class, agent_id)
            for agent_class, agent_id in distinct
            if cls.is_concrete_identifier(agent_class)
            and cls.is_concrete_identifier(agent_id)
            and checker.has_access(cls.agent_instance_user_rule(agent_class, agent_id))
        }

    @classmethod
    def scope_grants_full_access(cls, scope_access_rules: list[str] | None) -> bool:
        """Whether a credential is limited by nothing beyond its owner's roles and tenant: no scope, or one holding
        ``aihub.admin.>``."""
        return scope_access_rules is None or cls.FULL_ACCESS_RULE in scope_access_rules

    @classmethod
    def scope_permits_every_agent(cls, scope_access_rules: list[str] | None) -> bool:
        """Whether a scope reaches all agent instances, so callers can skip checking a user's threads one by one."""
        return cls.scope_permits(scope_access_rules, _EVERY_AGENT_INSTANCE)

    @staticmethod
    def validate_user_access_rule(access_rule: str) -> bool:
        """Ensures a users access_rules follows the strict format."""
        if not access_rule.startswith((_USER_PREFIX, _ADMIN_PREFIX)):
            return False
        if not re.fullmatch(r"[a-zA-Z0-9\.\-\_\*\>]+", access_rule):
            return False
        parts = access_rule.split(".")
        if ">" in parts and parts[-1] != ">":
            return False
        return True

    @staticmethod
    def validate_permission_template(template: str):
        """Ensures a permission template follows the strict format."""
        if not template.startswith((_USER_PREFIX, _ADMIN_PREFIX)):
            raise ValueError(
                f"Invalid permission template: Must start with 'aihub.user.' or 'aihub.admin.'. Got: {template}"
            )
        parts = template.split(".")
        for part in parts:
            is_valid_token = re.fullmatch(r"[a-z0-9\-\_]+", part, re.IGNORECASE)
            is_special_wildcard = part in ["?*", "?>", "*"]
            if not (is_valid_token or is_special_wildcard):
                raise ValueError(f"Invalid permission template: Contains invalid token '{part}' in '{template}'")
        if "?>" in parts and parts[-1] != "?>":
            raise ValueError(f"Invalid permission template: '?>' must be the last token. Got: {template}")
        if "*" in parts and (parts[-1] != "*" or len(parts) < 5):
            raise ValueError(
                f"Invalid permission template: '*' may only close a template below a named resource. Got: {template}"
            )

    def _get_validated_access_rules(self, access_rules: list[str]) -> set[str]:
        """Filters and validates the user's access_rules."""
        validated = set()
        for access_rule in access_rules:
            if self.validate_user_access_rule(access_rule):
                validated.add(access_rule)
        return validated

    def _access_rule_matches_concrete_permission(self, user_access_rule: str, concrete_permission: str) -> bool:
        """Checks if a users access rule (with * or >) matches a specific permission string."""
        access_rule_parts = user_access_rule.split(".")
        permission_parts = concrete_permission.split(".")
        for i, part in enumerate(access_rule_parts):
            if part == ">":
                return i < len(permission_parts)
            if i >= len(permission_parts):
                return False
            if part != "*" and part != permission_parts[i]:
                return False
        return len(access_rule_parts) == len(permission_parts)

    def _access_rule_fulfills_implicit_template(self, access_rule: str, implicit_template: str) -> bool:
        """Checks if a users access rule fulfills a permission template with '?*' or '?>'."""
        access_rule_parts = access_rule.split(".")
        template_parts = implicit_template.split(".")
        ti, ri = 0, 0
        while ti < len(template_parts) and ri < len(access_rule_parts):
            t_part, r_part = template_parts[ti], access_rule_parts[ri]
            if r_part == ">":
                return ti < len(template_parts)
            if t_part == "?>":
                return ri < len(access_rule_parts)
            if r_part == "*" or t_part == "?*":
                ti, ri = ti + 1, ri + 1
                continue
            if r_part != t_part:
                return False
            ti, ri = ti + 1, ri + 1
        return self._unconsumed_parts_match(access_rule_parts[ri:], template_parts[ti:])

    @staticmethod
    def _unconsumed_parts_match(access_rule_remainder: list[str], template_remainder: list[str]) -> bool:
        """Decides the walk once either side runs out: a rule continuing with '>' covers whatever the
        template still asks for, and an exhausted rule still satisfies a '?>' naming its own subtree root."""
        if access_rule_remainder[:1] == [">"]:
            return True
        if access_rule_remainder:
            return False
        return template_remainder in ([], ["?>"])

    @staticmethod
    def require_literal_segments(*segments: str) -> None:
        """Raises unless every value is a single literal rule segment.

        Called before a resource name is written into a granted rule: a name holding ``.``, ``*`` or ``>`` would
        turn the rule into a wildcard over other resources.
        """
        for segment in segments:
            if not AccessChecker.is_concrete_identifier(segment):
                raise ValueError(f"'{segment}' cannot be named in an access rule.")

    @staticmethod
    def is_concrete_identifier(value: str | None) -> bool:
        """Whether an agent or process id can be checked at all. Callers holding an id from a request deny
        one that cannot, because the instance rule builders raise on it."""
        return value is not None and _IDENTIFIER_SEGMENT.fullmatch(value) is not None

    @staticmethod
    def _identifier_segment(value: str | None) -> str:
        """A concrete resource identifier as one rule token.

        A missing id must never become a token: ``None`` would render as the literal ``None`` and be matched
        by every broad rule such as ``aihub.user.>``, and a wildcard would turn a concrete check into an
        implicit one.
        """
        if not AccessChecker.is_concrete_identifier(value):
            raise ValueError(f"Not a concrete resource identifier: {value!r}")
        return value

    @staticmethod
    def _instance_rule(prefix: str, resource: str, resource_class: str | None, resource_id: str | None) -> str:
        class_segment = AccessChecker._identifier_segment(resource_class)
        id_segment = AccessChecker._identifier_segment(resource_id)
        return f"{prefix}{resource}.{class_segment}.{id_segment}"

    @staticmethod
    def agent_instance_admin_rule(agent_class: str, agent_id: str) -> str:
        """Canonical admin permission for a specific agent instance (not the agent class/blueprint)."""
        return AccessChecker._instance_rule(_ADMIN_PREFIX, "agent", agent_class, agent_id)

    @staticmethod
    def agent_instance_user_rule(agent_class: str, agent_id: str) -> str:
        """Canonical user permission for a specific agent instance (not the agent class/blueprint)."""
        return AccessChecker._instance_rule(_USER_PREFIX, "agent", agent_class, agent_id)

    @staticmethod
    def knowledge_database_admin_rule(database: str) -> str:
        """Canonical admin permission for one knowledge database."""
        return f"{_ADMIN_PREFIX}knowledge.{database}"

    @staticmethod
    def knowledge_database_user_rule(database: str) -> str:
        """Canonical user permission for one knowledge database."""
        return f"{_USER_PREFIX}knowledge.{database}"

    @staticmethod
    def knowledge_namespace_admin_rule(database: str, namespace: str) -> str:
        """Canonical admin permission for one namespace inside a knowledge database."""
        return f"{_ADMIN_PREFIX}knowledge.{database}.{namespace}"

    @staticmethod
    def knowledge_namespace_user_rule(database: str, namespace: str) -> str:
        """Canonical user permission for one namespace inside a knowledge database."""
        return f"{_USER_PREFIX}knowledge.{database}.{namespace}"

    @staticmethod
    def knowledge_all_namespaces_user_rule(database: str) -> str:
        """Template satisfied only by a rule covering every namespace of the database (``.*`` or ``.>``).

        Reading a whole database, as a retriever configured without namespaces does, needs this; a rule
        naming one namespace must not qualify.
        """
        return f"{_USER_PREFIX}knowledge.{database}.*"

    @staticmethod
    def model_user_rule(model_capability: str, model_name: str) -> str:
        """Canonical user permission for a specific llm (not the llm capability e.x. reranking, text etc.)."""
        normalized_capability = AccessChecker._normalize_model_segment(model_capability)
        normalized_model = AccessChecker._normalize_model_segment(model_name)
        return f"{_USER_PREFIX}model.{normalized_capability}.{normalized_model}"

    @staticmethod
    def _normalize_model_segment(value: str) -> str:
        """Collapse a model identifier into one permission segment.

        Model names carry version dots and provider slashes (``gpt-4.1``,
        ``text-generation/gpt-4``) that the matcher would otherwise read as extra
        hierarchy levels — or reject outright. Mapping every character outside
        ``[a-zA-Z0-9_-]`` to ``_`` keeps the name on a single level so a capability
        wildcard (``...text-generation.*``) covers it.
        """
        return re.sub(r"[^a-zA-Z0-9_-]", "_", value)

    @staticmethod
    def normalize_model_access_rule(rule: str) -> str:
        """Collapses the model-name part of a model access rule to a single segment (``.``/``/`` → ``_``).

        A hand-authored rule such as ``aihub.user.model.text-generation.Kimi-K2.6`` reads its version dot
        as a hierarchy separator, so it can never match the template ``model_user_rule`` builds (which
        normalizes the name to ``Kimi-K2_6``). Rewriting the name on save makes the two sides line up.
        Wildcard tails (``*``/``>``) and non-model rules pass through unchanged, and the transform is
        idempotent (an already-normalized name has no characters left to collapse).
        """
        for prefix in (_USER_PREFIX, _ADMIN_PREFIX):
            model_prefix = f"{prefix}model."
            if not rule.startswith(model_prefix):
                continue
            capability, separator, model_name = rule[len(model_prefix) :].partition(".")
            if not separator or "*" in model_name or ">" in model_name:
                return rule
            return f"{model_prefix}{capability}.{AccessChecker._normalize_model_segment(model_name)}"
        return rule

    @classmethod
    def rules_grant_admin_to_agent_instance(cls, rules: list[str], agent_class: str, agent_id: str) -> bool:
        """Whether a flat rule list already grants admin to a concrete agent instance.

        Used to decide whether a per-instance grant is redundant (e.g. a tenant already
        holding ``aihub.admin.>``), without the two-tier tenant/user evaluation.
        """
        return cls.rules_grant_admin(rules, cls.agent_instance_admin_rule(agent_class, agent_id))

    @classmethod
    def rules_grant_admin(cls, rules: list[str], admin_permission: str) -> bool:
        """Whether a flat rule list already grants admin to a concrete permission.

        Used to decide whether a per-resource grant is redundant (e.g. a tenant already holding
        ``aihub.admin.>``), without the two-tier tenant/user evaluation.
        """
        checker = cls(user_access_rules=rules, tenant_access_rules=[])
        return any(
            checker._access_rule_matches_concrete_permission(access_rule, admin_permission)
            for access_rule in checker.user_admin_access_rules
        )

    def access_level(self, permission_template: str) -> AccessLevel:
        """
        Checks for the highest level of permission (Admin, User, or Denied).

        CRITICAL: Tenant access rules act as a BOUNDARY/CEILING for user permissions, and so does an API token's scope.
        The access level returned is the MINIMUM of:
        1. Tenant's access level (what the tenant allows)
        2. User's access level (what the user has been granted)
        3. Scope's access level (what the token was limited to), when the credential has a scope

        If tenant has only user-level access, user is capped at user-level even if they have admin permissions.

        Sysadmins bypass every tier and always receive ``ACCESS_ADMIN``.
        """
        self.validate_permission_template(permission_template)

        if self.is_sys_admin:
            return AccessLevel.ACCESS_ADMIN
        match_func = (
            self._access_rule_fulfills_implicit_template
            if "?" in permission_template
            else self._access_rule_matches_concrete_permission
        )
        admin_perm_to_check = permission_template.replace(_USER_PREFIX, _ADMIN_PREFIX, 1)

        lowest_level = AccessLevel.ACCESS_ADMIN
        for tier_rules in self._tiers():
            tier_level = self._tier_access_level(tier_rules, permission_template, admin_perm_to_check, match_func)
            if tier_level.value < lowest_level.value:
                lowest_level = tier_level
            if lowest_level is AccessLevel.ACCESS_DENIED:
                break
        return lowest_level

    def _tiers(self) -> list[set[str]]:
        """The rule sets that each cap the result, tenant first so a tenant without access decides alone."""
        tiers = [self.tenant_valid_access_rules, self.user_valid_access_rules]
        if self.scope_valid_access_rules is not None:
            tiers.append(self.scope_valid_access_rules)
        return tiers

    @staticmethod
    def _tier_access_level(
        tier_rules: set[str],
        permission_template: str,
        admin_perm_to_check: str,
        match_func: Callable[[str, str], bool],
    ) -> AccessLevel:
        """One tier's level: admin when an admin rule matches, since admin implies user; user when the template is
        user-level and a user rule matches."""
        if any(match_func(rule, admin_perm_to_check) for rule in tier_rules if rule.startswith(_ADMIN_PREFIX)):
            return AccessLevel.ACCESS_ADMIN
        if permission_template.startswith(_USER_PREFIX) and any(
            match_func(rule, permission_template) for rule in tier_rules if rule.startswith(_USER_PREFIX)
        ):
            return AccessLevel.ACCESS_USER
        return AccessLevel.ACCESS_DENIED

    def has_access(self, permission_template: str) -> bool:
        """Convenience method to check if a user has access to a specific resource."""
        return self.access_level(permission_template) != AccessLevel.ACCESS_DENIED

    @staticmethod
    def process_root_admin_rule() -> str:
        """The bare process root that creating a process instance is guarded on. ``aihub.admin.process.>`` does
        not match it, since ``>`` needs at least one more token."""
        return f"{_ADMIN_PREFIX}process"

    @staticmethod
    def process_user_rule(process_class: str, process_id: str) -> str:
        """Canonical user-level permission rule for a specific process instance."""
        return AccessChecker._instance_rule(_USER_PREFIX, "process", process_class, process_id)

    @staticmethod
    def process_admin_rule(process_class: str, process_id: str) -> str:
        """Canonical admin-level permission rule for a specific process instance."""
        return AccessChecker._instance_rule(_ADMIN_PREFIX, "process", process_class, process_id)

    @staticmethod
    def service_user_rule(service_name: str) -> str:
        """Canonical user-level permission rule for a platform service."""
        return f"{_USER_PREFIX}service.{service_name}"

    @staticmethod
    def service_admin_rule(service_name: str) -> str:
        """Canonical admin-level permission rule for a platform service."""
        return f"{_ADMIN_PREFIX}service.{service_name}"

    def access_level_for_agent(self, agent_class: str, agent_id: str) -> AccessLevel:
        """Convenience method to check access level for a specific agent."""
        return self.access_level(self.agent_instance_user_rule(agent_class, agent_id))

    def has_access_to_agent(self, agent_class: str, agent_id: str) -> bool:
        """Convenience method to check access level for a specific agent."""
        return self.access_level_for_agent(agent_class, agent_id) != AccessLevel.ACCESS_DENIED

    def has_access_to_agent_class(self, agent_class: str) -> bool:
        """Whether the subject may reach this blueprint at all.

        Probes ``?>`` rather than ``?*`` because a tenant curated to the standard set holds the bare class
        root and nothing under it: ``?*`` demands a rule *below* the node, so it would answer no for a tenant
        that may create profiles of the class but has not created one yet.
        """
        return self.access_level(f"{_USER_PREFIX}agent.{agent_class}.?>") != AccessLevel.ACCESS_DENIED

    def has_access_to_knowledge_database(self, database: str) -> bool:
        """Whether the database shows up for the subject at all: any rule at or below it, a single namespace
        included."""
        return self.has_access(f"{self.knowledge_database_user_rule(database)}.?>")

    def has_access_to_knowledge_namespace(self, database: str, namespace: str) -> bool:
        return self.has_access(self.knowledge_namespace_user_rule(database, namespace))

    def has_access_to_all_knowledge_namespaces(self, database: str) -> bool:
        return self.has_access(self.knowledge_all_namespaces_user_rule(database))

    def access_level_for_model(self, model_capability: str, model_name: str) -> AccessLevel:
        """Convenience method to check access level for a specific model."""
        return self.access_level(self.model_user_rule(model_capability, model_name))

    def has_access_to_model(self, model_capability: str, model_name: str) -> bool:
        return self.access_level_for_model(model_capability, model_name) != AccessLevel.ACCESS_DENIED

    def has_access_to_model_capability(self, model_capability: str) -> bool:
        normalized_capability = AccessChecker._normalize_model_segment(model_capability)
        return self.access_level(f"aihub.user.model.{normalized_capability}.?*") != AccessLevel.ACCESS_DENIED

    def access_level_for_process(self, process_class: str, process_id: str) -> AccessLevel:
        """Convenience method to check access level for a specific process."""
        return self.access_level(self.process_user_rule(process_class, process_id))

    def has_access_to_process(self, process_class: str, process_id: str) -> bool:
        """Convenience method to check access level for a specific process."""
        return self.access_level_for_process(process_class, process_id) != AccessLevel.ACCESS_DENIED

    def has_access_to_process_class(self, process_class: str) -> bool:
        """Convenience method to check access level for a specific process."""
        return self.access_level(f"{_USER_PREFIX}process.{process_class}.?*") != AccessLevel.ACCESS_DENIED

    def access_level_for_service(self, service_name) -> AccessLevel:
        """Convenience method to check access level for a specific service."""
        return self.access_level(self.service_user_rule(service_name))

    def has_access_to_service(self, service_name) -> bool:
        """Convenience method to check access level for a specific service."""
        return self.access_level_for_service(service_name) != AccessLevel.ACCESS_DENIED
