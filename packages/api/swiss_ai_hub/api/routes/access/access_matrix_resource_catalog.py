import logging
from typing import TYPE_CHECKING

import httpx
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.infrastructure import OpenWebuiSettings
from swiss_ai_hub.core.routes import TenantScopedController

from swiss_ai_hub.api.routes.access.access_capability_service import (
    SERVICE_ADMIN_LABEL,
    SERVICE_USE_LABEL,
    AccessCapabilityService,
)
from swiss_ai_hub.api.routes.access.access_resource_enumerator import AccessResourceEnumerator
from swiss_ai_hub.api.routes.access.access_resource_node import AccessResourceNode
from swiss_ai_hub.api.routes.access.access_resource_tree import AccessResourceTree
from swiss_ai_hub.api.routes.access.dto.access_matrix_level import AccessMatrixLevel
from swiss_ai_hub.api.routes.access.dto.access_matrix_resource import AccessMatrixResource
from swiss_ai_hub.api.routes.access.dto.access_matrix_resource_type import AccessMatrixResourceType

if TYPE_CHECKING:
    from swiss_ai_hub.core.runners import Runner

logger = logging.getLogger(__name__)

# Family → (class user gates, instance user gates, admin gate). A resource is usable through every controller
# that reads its rule, not only its own: agent profiles are chatted with through the OpenAI-compatible path
# (``OpenaiService.chat_completion_with_assistants``) and a namespace's source documents are served by the file
# controller (``FileService._ensure_may_read_knowledge_file``). Managing stays on the family's own controller.
_FAMILY_GATES: dict[str, tuple[tuple[str, ...], tuple[str, ...], str]] = {
    "agent": (("agent",), ("agent", "openai"), "agent"),
    "process": (("process",), ("process",), "process"),
    "knowledge": (("knowledge",), ("knowledge", "file"), "knowledge"),
}
# The OpenAI-compatible path refuses agents that are not conversational, so its gate only counts for those.
_OPENAI_SERVICE_NAME = "openai"
_MODEL_SERVICE_NAME = "model"
_MODEL_USER_GATES = [_OPENAI_SERVICE_NAME]
_NO_CAPABILITIES: tuple[str | None, str | None] = (None, None)


class AccessMatrixResourceCatalog:
    """Lists every resource of the deployment as an access-matrix row: the rule it checks and the service gates
    in front of it. Read live on every call from the same sources as the capability catalogue, so a new
    service, agent, process, database or model appears without configuration."""

    @staticmethod
    async def build(
        runner: "Runner", t: LocaleHandler
    ) -> tuple[list[AccessMatrixResource], list[AccessMatrixResourceType]]:
        by_service: dict[str, TenantScopedController] = {}
        for controller in runner.controllers:
            if isinstance(controller, TenantScopedController):
                by_service.setdefault(controller.service_name, controller)
        sections = AccessMatrixResourceCatalog._service_sections(by_service, t)
        family_rows: dict[str, list[AccessMatrixResource]] = {}
        for family, resolver in AccessResourceEnumerator.resolvers().items():
            level_capabilities = AccessMatrixResourceCatalog._level_capabilities_for(by_service.get(family), t)
            family_rows[family] = AccessMatrixResourceCatalog._family_resources(
                family, await resolver(t), level_capabilities
            )
        family_rows[_MODEL_SERVICE_NAME], unavailable_types = await AccessMatrixResourceCatalog._model_resources(t)
        resources = AccessMatrixResourceCatalog._assemble(sections, family_rows)
        mounted = set(by_service)
        return [AccessMatrixResourceCatalog._with_mounted_gates(r, mounted) for r in resources], unavailable_types

    @staticmethod
    def _service_sections(
        by_service: dict[str, TenantScopedController], t: LocaleHandler
    ) -> list[tuple[AccessMatrixResource, list[AccessMatrixResource]]]:
        """One section per service gate with the service's resource-wide capabilities (memory, own files,
        create a database...), sorted by label like the capability catalogue."""
        return sorted(
            (AccessMatrixResourceCatalog._service_row(controller, t) for controller in by_service.values()),
            key=lambda pair: pair[0].label.lower(),
        )

    @staticmethod
    def _assemble(
        sections: list[tuple[AccessMatrixResource, list[AccessMatrixResource]]],
        family_rows: dict[str, list[AccessMatrixResource]],
    ) -> list[AccessMatrixResource]:
        """Families are keyed by service name, like the grant view, so each nests under its own service and the
        page reads as the grant view repeated across tenants. A family whose service is not mounted stays
        top-level."""
        remaining = dict(family_rows)
        resources: list[AccessMatrixResource] = []
        for service_row, capability_rows in sections:
            nested = [
                AccessMatrixResourceCatalog._nested_under(resource, service_row.technical_name)
                for resource in remaining.pop(service_row.technical_name, [])
            ]
            resources += [service_row, *capability_rows, *nested]
        for rows in remaining.values():
            resources += rows
        return resources

    @staticmethod
    def _nested_under(resource: AccessMatrixResource, service_name: str) -> AccessMatrixResource:
        return resource.model_copy(
            update={"parent_key": resource.parent_key or f"service:{service_name}", "depth": resource.depth + 1}
        )

    @staticmethod
    def _service_row(
        controller: TenantScopedController, t: LocaleHandler
    ) -> tuple[AccessMatrixResource, list[AccessMatrixResource]]:
        """A user-form route never gives more than user access, so those rows stop there; a service row only
        shows admin where the service has admin-service routes to use it on."""
        service_name = controller.service_name
        all_templates, resource_guards = AccessCapabilityService.annotated_resource_guards(controller)
        parent_key = f"service:{service_name}"
        administrable = AccessChecker.service_admin_rule(service_name) in all_templates
        service_row = AccessMatrixResource(
            key=parent_key,
            type=AccessMatrixResourceType.SERVICE,
            label=t.extract(controller.name),
            technical_name=service_name,
            icon=getattr(controller, "icon", None),
            rule=AccessChecker.service_user_rule(service_name),
            user_capability=t.extract(SERVICE_USE_LABEL),
            admin_capability=t.extract(SERVICE_ADMIN_LABEL) if administrable else None,
            max_level=AccessMatrixLevel.ADMIN if administrable else AccessMatrixLevel.USER,
        )
        children = [
            AccessMatrixResource(
                key=f"{parent_key}:{template}",
                type=AccessMatrixResourceType.SERVICE,
                label=t.extract(meta.label),
                technical_name=template,
                description=t.extract(meta.description),
                parent_key=parent_key,
                depth=1,
                rule=template,
                user_gates=[service_name],
                admin_gate=service_name,
                max_level=(
                    AccessMatrixLevel.USER
                    if template.startswith(AccessChecker.USER_PREFIX)
                    else AccessMatrixLevel.ADMIN
                ),
            )
            for template, meta in resource_guards.items()
            if "{" not in template
        ]
        children.sort(key=lambda child: child.label.lower())
        return service_row, children

    @staticmethod
    def _level_capabilities_for(
        controller: TenantScopedController | None, t: LocaleHandler
    ) -> dict[int, tuple[str | None, str | None]]:
        """What user and admin access mean on a class (one path parameter) and on an instance (two), in the labels
        of the controller's own annotated routes, so a cell's tooltip uses the grant view's words."""
        if controller is None:
            return {}
        _, resource_guards = AccessCapabilityService.annotated_resource_guards(controller)
        labels: dict[tuple[int, str], list[str]] = {}
        for template, meta in resource_guards.items():
            for prefix in (AccessChecker.USER_PREFIX, AccessChecker.ADMIN_PREFIX):
                if template.startswith(prefix):
                    labels.setdefault((template.count("{"), prefix), []).append(t.extract(meta.label))

        def joined(arity: int, prefix: str) -> str | None:
            return ", ".join(dict.fromkeys(labels.get((arity, prefix), []))) or None

        return {
            arity: (joined(arity, AccessChecker.USER_PREFIX), joined(arity, AccessChecker.ADMIN_PREFIX))
            for arity in (1, 2)
        }

    @staticmethod
    def _family_resources(
        family: str, tree: AccessResourceTree, level_capabilities: dict[int, tuple[str | None, str | None]]
    ) -> list[AccessMatrixResource]:
        """A row per class (or database), each directly followed by its instances (or namespaces)."""
        resources: list[AccessMatrixResource] = []
        for class_node in sorted(tree.classes, key=lambda node: node.label.lower()):
            class_row = AccessMatrixResourceCatalog._class_row(
                family, class_node, level_capabilities.get(1, _NO_CAPABILITIES)
            )
            resources.append(class_row)
            instance_nodes = sorted(tree.instances_by_class.get(class_node.value, []), key=lambda n: n.label.lower())
            resources += [
                AccessMatrixResourceCatalog._instance_row(
                    family, class_row, instance_node, level_capabilities.get(2, _NO_CAPABILITIES)
                )
                for instance_node in instance_nodes
            ]
        return resources

    @staticmethod
    def _class_row(
        family: str, node: AccessResourceNode, capabilities: tuple[str | None, str | None]
    ) -> AccessMatrixResource:
        """An agent class is admin where its profiles may be created (the concrete class rule) and user where it
        is listed (any rule beneath it). A process class has no rule of its own, so its row is a header. A
        database row checks the database's admin rule only, because "Manage" is the one thing the grant view grants
        on a whole database: the bare user rule opens no folder, and reading is granted per folder."""
        match family:
            case "agent":
                rule = f"{AccessChecker.USER_PREFIX}agent.{node.value}"
                visibility_rule = f"{rule}.?>"
            case "process":
                rule = None
                visibility_rule = None
            case "knowledge":
                rule = AccessChecker.knowledge_database_admin_rule(node.value)
                visibility_rule = None
            case _:
                raise ValueError(f"No access-matrix rule for resource family {family!r}")
        class_user_gates, _, admin_gate = _FAMILY_GATES[family]
        unaddressable = not AccessChecker.is_concrete_identifier(node.value)
        return AccessMatrixResource(
            key=f"{family}:{node.value}",
            type=AccessMatrixResourceType(family),
            label=node.label,
            technical_name=node.value,
            icon=node.icon,
            rule=None if unaddressable else rule,
            visibility_rule=None if unaddressable else visibility_rule,
            user_capability=capabilities[0],
            admin_capability=capabilities[1],
            user_gates=list(class_user_gates),
            admin_gate=admin_gate,
            unaddressable=unaddressable,
        )

    @staticmethod
    def _instance_row(
        family: str,
        class_row: AccessMatrixResource,
        node: AccessResourceNode,
        capabilities: tuple[str | None, str | None],
    ) -> AccessMatrixResource:
        _, instance_user_gates, admin_gate = _FAMILY_GATES[family]
        unaddressable = class_row.unaddressable or not AccessChecker.is_concrete_identifier(node.value)
        return AccessMatrixResource(
            key=f"{class_row.key}:{node.value}",
            type=class_row.type,
            label=node.label,
            technical_name=node.value,
            parent_key=class_row.key,
            depth=1,
            rule=None
            if unaddressable
            else AccessMatrixResourceCatalog._instance_rule(family, class_row.technical_name, node.value),
            user_capability=capabilities[0],
            admin_capability=capabilities[1],
            user_gates=[gate for gate in instance_user_gates if gate != _OPENAI_SERVICE_NAME or node.is_conversational],
            admin_gate=admin_gate,
            unaddressable=unaddressable,
        )

    @staticmethod
    def _instance_rule(family: str, class_value: str, instance_value: str) -> str:
        match family:
            case "agent":
                return AccessChecker.agent_instance_user_rule(class_value, instance_value)
            case "process":
                return AccessChecker.process_user_rule(class_value, instance_value)
            case "knowledge":
                return AccessChecker.knowledge_namespace_user_rule(class_value, instance_value)
            case _:
                raise ValueError(f"No access-matrix rule for resource family {family!r}")

    @staticmethod
    async def _model_resources(
        t: LocaleHandler,
    ) -> tuple[list[AccessMatrixResource], list[AccessMatrixResourceType]]:
        """Unlike the default tenant rules, which answer 503 when the model gateway is down because they cannot
        produce a correct ceiling without it, the matrix stays correct for every other type. It leaves the
        models out and says so, because an outage is exactly when a sysadmin may be auditing access. The
        settings are read outside the guarded call, so a misconfiguration fails loudly instead of hiding models."""
        conversation_metadata_model = OpenWebuiSettings().CONVERSATION_METADATA_MODEL
        try:
            models_by_capability = await AccessCapabilityService.available_models_by_capability()
        except (httpx.HTTPError, KeyError, ValueError) as roster_error:
            logger.warning("Leaving models out of the access matrix, the model roster is unavailable: %s", roster_error)
            return [], [AccessMatrixResourceType.MODEL]
        return AccessMatrixResourceCatalog._model_rows(models_by_capability, conversation_metadata_model, t), []

    @staticmethod
    def _model_rows(
        models_by_capability: dict[str, list[str]], conversation_metadata_model: str, t: LocaleHandler
    ) -> list[AccessMatrixResource]:
        """A model check is yes or no, so model rows stop at user. No rule covers a whole capability, so its row
        is a header."""
        resources: list[AccessMatrixResource] = []
        for capability in sorted(models_by_capability, key=str.lower):
            parent_key = f"model:{capability}"
            resources.append(
                AccessMatrixResource(
                    key=parent_key,
                    type=AccessMatrixResourceType.MODEL,
                    label=AccessCapabilityService.prettify_capability(capability),
                    technical_name=capability,
                )
            )
            resources += [
                AccessMatrixResource(
                    key=f"{parent_key}:{name}",
                    type=AccessMatrixResourceType.MODEL,
                    label=name,
                    technical_name=f"{capability}/{name}",
                    parent_key=parent_key,
                    depth=1,
                    rule=AccessChecker.model_user_rule(capability, name),
                    description=AccessMatrixResourceCatalog._model_description(
                        capability, name, conversation_metadata_model, t
                    ),
                    user_gates=list(_MODEL_USER_GATES),
                    max_level=AccessMatrixLevel.USER,
                )
                for name in sorted(models_by_capability[capability], key=str.lower)
            ]
        return resources

    @staticmethod
    def _model_description(
        capability: str, name: str, conversation_metadata_model: str, t: LocaleHandler
    ) -> str | None:
        """Only a model that does more than answer chats gets a description, so the generic "use this model" is
        not repeated on every row."""
        note = AccessCapabilityService.model_note(capability, name, conversation_metadata_model)
        return t.extract(note) if note else None

    @staticmethod
    def _with_mounted_gates(resource: AccessMatrixResource, mounted: set[str]) -> AccessMatrixResource:
        """A gate whose controller this runner does not serve cannot lock anything, so it is dropped; a row left
        without a user gate has no gate at all."""
        user_gates = [gate for gate in resource.user_gates if gate in mounted]
        admin_gate = resource.admin_gate if user_gates and resource.admin_gate in mounted else None
        return resource.model_copy(update={"user_gates": user_gates, "admin_gate": admin_gate})
