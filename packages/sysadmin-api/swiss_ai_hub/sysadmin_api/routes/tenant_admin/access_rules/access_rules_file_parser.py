import yaml
from fastapi import HTTPException
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.auth.realm_roles import SYS_ADMIN_ROLE
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file import AccessRulesFile
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.access_rules.access_rules_file_role import AccessRulesFileRole

# The same limits as CreateRoleRequest in packages/api, which the role editor goes through.
_MAX_ROLE_NAME_LENGTH = 120
_MAX_ROLE_DESCRIPTION_LENGTH = 500
_YAML_NULL_TAG = "tag:yaml.org,2002:null"
_TOP_LEVEL_KEYS = {"tenant_name", "tenant_rules", "roles"}
_ROLE_KEYS = {"name", "description", "rules"}


class AccessRulesFileParser:
    """Reads an access rules file from its YAML node tree rather than from plain data, so every rejection can
    name the line an admin has to fix in their editor. The first problem rejects the whole file."""

    @classmethod
    def parse(cls, content: str) -> AccessRulesFile:
        root = cls._compose(content)
        if root is None:
            return AccessRulesFile()
        mapping = cls._mapping(root, "the file")
        cls._reject_unknown_keys(mapping, _TOP_LEVEL_KEYS)
        tenant_name_node = cls._value(mapping, "tenant_name")
        tenant_rules_node = cls._value(mapping, "tenant_rules")
        roles_node = cls._value(mapping, "roles")
        return AccessRulesFile(
            tenant_name=cls._text(tenant_name_node, "The tenant name").strip() or None if tenant_name_node else None,
            tenant_rules=cls._rules(tenant_rules_node) if tenant_rules_node else None,
            roles=cls._roles(roles_node) if roles_node else [],
        )

    @staticmethod
    def _compose(content: str) -> Node | None:
        try:
            return yaml.compose(content, Loader=yaml.SafeLoader)
        except yaml.MarkedYAMLError as error:
            mark = error.problem_mark or error.context_mark
            line = mark.line + 1 if mark else 1
            raise HTTPException(status_code=422, detail=f"Line {line}: not valid YAML ({error.problem}).")

    @staticmethod
    def _reject(node: Node, message: str) -> HTTPException:
        return HTTPException(status_code=422, detail=f"Line {node.start_mark.line + 1}: {message}")

    @classmethod
    def _mapping(cls, node: Node, what: str) -> MappingNode:
        if not isinstance(node, MappingNode):
            raise cls._reject(node, f"{what} must be a set of 'key: value' entries.")
        return node

    @classmethod
    def _sequence(cls, node: Node, what: str) -> SequenceNode:
        if not isinstance(node, SequenceNode):
            raise cls._reject(node, f"{what} must be a list of '- ' entries.")
        return node

    @classmethod
    def _text(cls, node: Node, what: str) -> str:
        if not isinstance(node, ScalarNode) or node.tag == _YAML_NULL_TAG:
            raise cls._reject(node, f"{what} must be plain text.")
        return node.value

    @classmethod
    def _value(cls, mapping: MappingNode, key: str) -> Node | None:
        return next((value for key_node, value in mapping.value if key_node.value == key), None)

    @classmethod
    def _reject_unknown_keys(cls, mapping: MappingNode, allowed: set[str]) -> None:
        """Also rejects a repeated key: plain YAML would keep the last one silently, so the admin would not learn
        that the first was ignored."""
        seen: set[str] = set()
        for key_node, _ in mapping.value:
            key = cls._text(key_node, "A key")
            if key not in allowed:
                raise cls._reject(key_node, f"unknown key '{key}', expected one of {', '.join(sorted(allowed))}.")
            if key in seen:
                raise cls._reject(key_node, f"key '{key}' appears more than once.")
            seen.add(key)

    @classmethod
    def _rules(cls, node: Node) -> list[str]:
        """A key with nothing under it means an empty list: what is left after deleting every rule in an editor."""
        if isinstance(node, ScalarNode) and node.tag == _YAML_NULL_TAG:
            return []
        rules: list[str] = []
        for rule_node in cls._sequence(node, "Rules").value:
            rule = cls._text(rule_node, "A rule")
            if not AccessChecker.validate_user_access_rule(rule):
                raise cls._reject(rule_node, f"invalid access rule '{rule}'.")
            rule = AccessChecker.normalize_model_access_rule(rule)
            if rule not in rules:
                rules.append(rule)
        return rules

    @classmethod
    def _roles(cls, node: Node) -> list[AccessRulesFileRole]:
        roles: list[AccessRulesFileRole] = []
        for role_node in cls._sequence(node, "Roles").value:
            role = cls._role(cls._mapping(role_node, "A role"))
            if any(existing.name == role.name for existing in roles):
                raise cls._reject(role_node, f"role '{role.name}' appears more than once.")
            roles.append(role)
        return roles

    @classmethod
    def _role(cls, mapping: MappingNode) -> AccessRulesFileRole:
        cls._reject_unknown_keys(mapping, _ROLE_KEYS)
        name_node = cls._value(mapping, "name")
        if name_node is None:
            raise cls._reject(mapping, "a role needs a 'name'.")
        name = cls._text(name_node, "A role name").strip()
        if not name or len(name) > _MAX_ROLE_NAME_LENGTH:
            raise cls._reject(name_node, f"a role name must have 1 to {_MAX_ROLE_NAME_LENGTH} characters.")
        if name == SYS_ADMIN_ROLE:
            raise cls._reject(name_node, f"the role name '{SYS_ADMIN_ROLE}' is reserved for system administrators.")
        description_node = cls._value(mapping, "description")
        if description_node is None:
            raise cls._reject(mapping, f"role '{name}' needs a 'description'.")
        description = cls._text(description_node, "A role description").strip()
        if not description or len(description) > _MAX_ROLE_DESCRIPTION_LENGTH:
            raise cls._reject(
                description_node, f"a role description must have 1 to {_MAX_ROLE_DESCRIPTION_LENGTH} characters."
            )
        rules_node = cls._value(mapping, "rules")
        return AccessRulesFileRole(
            name=name, description=description, rules=cls._rules(rules_node) if rules_node else []
        )
