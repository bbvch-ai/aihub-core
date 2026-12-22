from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import KnowledgeReference, NoticeKind, NoticeSeverity, StopEvent
from swiss_ai_hub.core.generative_ai import UserScopedRetrievers
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.namespace_selection_agent.configs.namespace_selection_agent_config import (
    NamespaceSelectionAgentConfig,
)
from swiss_ai_hub.agent.rag.inaccessible_knowledge import InaccessibleKnowledge


class ReadableSelection:
    """Keeps a proposed or stored namespace selection to what the asking user may read right now, and always to the
    scope of the API token that started the run.

    A selection outlives the turn it was approved in, and the delegated RAG profile may not restrict access itself,
    so access revoked since then must be enforced before every hand-over, not only when the options are offered.
    A selection approved in an unscoped turn may also reach past a later turn's scope.
    """

    @staticmethod
    def narrow(
        selection: dict[str, str], agent_config: NamespaceSelectionAgentConfig, access: AccessChecker | None
    ) -> dict[str, str]:
        narrowing = UserScopedRetrievers.narrowing_checker(access, agent_config.restrict_to_user_access)
        if narrowing is None:
            return selection
        readable = UserScopedRetrievers.readable_namespaces(narrowing, ReadableSelection.by_bucket(selection))
        return {bucket: namespaces[0] for bucket, namespaces in readable.items()}

    @staticmethod
    def by_bucket(selection: dict[str, str]) -> dict[str, list[str]]:
        """A selection in the shape a check or a refusal over several namespaces per bucket takes."""
        return {bucket: [namespace] for bucket, namespace in selection.items()}

    @staticmethod
    async def refuse(
        namespaces_by_bucket: dict[str, list[str]], displayer: EventDisplayer, t: LocaleHandler
    ) -> StopEvent:
        """Say why nothing is searched, since an empty hand-over would read as "the documents do not cover this".

        The namespaces are named on purpose, though the user may read none of them: the names of an agent's
        collections are not secret, and without them the user cannot tell an administrator what to grant. Buckets are
        taken as database names, as this agent's access checks and its hand-over to RAG do.
        """
        references = [
            KnowledgeReference(database=bucket, namespace=namespace)
            for bucket, namespaces in namespaces_by_bucket.items()
            for namespace in namespaces
        ]
        await displayer.display_notice(
            NoticeKind.NO_ACCESSIBLE_KNOWLEDGE,
            t("agent.namespace_selection_agent.messages.no_accessible_knowledge"),
            items=await InaccessibleKnowledge.labels_of(references, t),
            severity=NoticeSeverity.WARNING,
            hint=t("agent.base_agent.notice.access_hint"),
        )
        return StopEvent()
