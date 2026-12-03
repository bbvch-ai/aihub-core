from collections.abc import Awaitable, Callable

from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.api.routes.access.access_resource_node import AccessResourceNode
from swiss_ai_hub.api.routes.access.access_resource_tree import AccessResourceTree


class AccessResourceEnumerator:
    """Enumerates the agents, processes and knowledge databases of the deployment, unfiltered by any subject.

    Shared by the capability catalogue and the access matrix so both list the same resources; filtering by a
    subject's rules happens downstream in each.
    """

    @staticmethod
    def resolvers() -> dict[str, Callable[[LocaleHandler], Awaitable[AccessResourceTree]]]:
        """Keyed by service name. Adding an enumerable service is a new entry here plus its ``*_tree`` method."""
        return {
            "agent": AccessResourceEnumerator.agent_tree,
            "process": AccessResourceEnumerator.process_tree,
            "knowledge": AccessResourceEnumerator.knowledge_tree,
        }

    @staticmethod
    async def agent_tree(t: LocaleHandler) -> AccessResourceTree:
        # Imported here, not at module load, to break the import cycle (these services import API DTOs that
        # transitively reach this module).
        from swiss_ai_hub.api.routes.agent.agent_service import AgentService

        classes = [
            AccessResourceNode(
                value=agent_class.agent_class,
                label=t.extract(agent_class.name),
                icon=getattr(agent_class, "icon", None),
            )
            for agent_class in await AgentService.get_agent_classes(t)
        ]
        instances_by_class: dict[str, list[AccessResourceNode]] = {}
        for instance in await AgentService.get_all_agent_instances(t):
            instances_by_class.setdefault(instance.agent_class, []).append(
                AccessResourceNode(
                    value=instance.agent_id,
                    label=instance.name,
                    is_conversational=getattr(instance, "is_conversational", None),
                )
            )
        return AccessResourceTree(
            classes=classes, instances_by_class=instances_by_class, param_names=("agent_class", "agent_id")
        )

    @staticmethod
    async def process_tree(t: LocaleHandler) -> AccessResourceTree:
        from swiss_ai_hub.api.routes.process.process_service import ProcessService

        classes = [
            AccessResourceNode(
                value=process_class.process_class,
                label=t.extract(process_class.name),
                icon=getattr(process_class, "icon", None),
            )
            for process_class in await ProcessService.get_process_classes(t)
        ]
        instances_by_class: dict[str, list[AccessResourceNode]] = {}
        for instance in await ProcessService.get_all_process_instances(t):
            instances_by_class.setdefault(instance.process_class, []).append(
                AccessResourceNode(value=instance.process_id, label=instance.process_config.name)
            )
        return AccessResourceTree(
            classes=classes, instances_by_class=instances_by_class, param_names=("process_class", "process_id")
        )

    @staticmethod
    async def knowledge_tree(t: LocaleHandler) -> AccessResourceTree:
        from swiss_ai_hub.api.routes.knowledge.knowledge_service import KnowledgeService

        databases: list[AccessResourceNode] = []
        namespaces_by_database: dict[str, list[AccessResourceNode]] = {}
        for database in KnowledgeService.get_database_names(t):
            databases.append(AccessResourceNode(value=database.name, label=database.display_name or database.name))
            namespaces_by_database[database.name] = [
                AccessResourceNode(value=name, label=display_name or name)
                for name, display_name in database.namespace_display_names.items()
            ]
        return AccessResourceTree(
            classes=databases, instances_by_class=namespaces_by_database, param_names=("database", "namespace")
        )
