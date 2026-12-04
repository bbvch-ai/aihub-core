from swiss_ai_hub.core.auth import AccessChecker

from swiss_ai_hub.api.routes.access.dto.access_matrix_cell import AccessMatrixCell
from swiss_ai_hub.api.routes.access.dto.access_matrix_level import AccessMatrixLevel
from swiss_ai_hub.api.routes.access.dto.access_matrix_resource import AccessMatrixResource
from swiss_ai_hub.api.routes.access.dto.access_matrix_row import AccessMatrixRow


class AccessMatrixEvaluator:
    """Evaluates access-matrix rows for any named set of subjects (tenants here, users of one tenant for the
    per-tenant matrix) with the same ``AccessChecker`` calls enforcement makes.

    The route guard checks a service gate as yes or no, then the route's own rule. So a closed gate empties the
    cell, and an open gate never lowers it, except that a gate in front of user routes only (the OpenAI path to
    an agent) gives no more than user access while the administering service stays closed.
    """

    @staticmethod
    def evaluate(resources: list[AccessMatrixResource], subjects: dict[str, AccessChecker]) -> list[AccessMatrixRow]:
        gate_caches: dict[str, dict[str, bool]] = {subject_id: {} for subject_id in subjects}
        return [
            AccessMatrixRow.from_resource(resource, AccessMatrixEvaluator._cells(resource, subjects, gate_caches))
            for resource in resources
        ]

    @staticmethod
    def _cells(
        resource: AccessMatrixResource,
        subjects: dict[str, AccessChecker],
        gate_caches: dict[str, dict[str, bool]],
    ) -> dict[str, AccessMatrixCell]:
        if resource.rule is None:
            return {}
        return {
            subject_id: AccessMatrixEvaluator._cell(resource, checker, gate_caches[subject_id])
            for subject_id, checker in subjects.items()
        }

    @staticmethod
    def _cell(resource: AccessMatrixResource, checker: AccessChecker, gate_cache: dict[str, bool]) -> AccessMatrixCell:
        rule_level = AccessMatrixEvaluator._rule_level(resource, checker)
        if not resource.user_gates:
            return AccessMatrixCell(level=rule_level, rule_level=rule_level)

        def is_open(service_name: str) -> bool:
            if service_name not in gate_cache:
                gate_cache[service_name] = checker.has_access_to_service(service_name)
            return gate_cache[service_name]

        if resource.admin_gate is not None and is_open(resource.admin_gate):
            return AccessMatrixCell(level=rule_level, rule_level=rule_level)
        if any(is_open(gate) for gate in resource.user_gates):
            limited_to_user = rule_level is AccessMatrixLevel.ADMIN and resource.admin_gate is not None
            return AccessMatrixCell(
                level=AccessMatrixEvaluator._capped(rule_level, AccessMatrixLevel.USER),
                rule_level=rule_level,
                closed_gates=[resource.admin_gate] if limited_to_user else [],
            )
        return AccessMatrixCell(
            level=AccessMatrixLevel.NONE,
            rule_level=rule_level,
            closed_gates=list(resource.user_gates) if rule_level is not AccessMatrixLevel.NONE else [],
        )

    @staticmethod
    def _rule_level(resource: AccessMatrixResource, checker: AccessChecker) -> AccessMatrixLevel:
        """A row with a visibility rule (an agent class) is user wherever anything beneath it is granted, and
        admin only where its own rule is."""
        level = AccessMatrixLevel.from_access_level(checker.access_level(resource.rule))
        if (
            level is not AccessMatrixLevel.ADMIN
            and resource.visibility_rule is not None
            and checker.has_access(resource.visibility_rule)
        ):
            level = AccessMatrixLevel.USER
        return AccessMatrixEvaluator._capped(level, resource.max_level)

    @staticmethod
    def _capped(level: AccessMatrixLevel, ceiling: AccessMatrixLevel) -> AccessMatrixLevel:
        return ceiling if level.rank > ceiling.rank else level
