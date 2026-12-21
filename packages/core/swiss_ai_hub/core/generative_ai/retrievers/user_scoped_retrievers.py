import asyncio
from collections.abc import Callable

from mongoengine import DoesNotExist

from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.events.agent.user.knowledge_reference import KnowledgeReference
from swiss_ai_hub.core.generative_ai.retrievers.knowledge_retriever_config import KnowledgeRetrieverConfig
from swiss_ai_hub.core.generative_ai.retrievers.retrieval_runtime_config import RetrievalRuntimeConfig
from swiss_ai_hub.core.persistence.rag.datalake.entities.bucket_entity import BucketEntity
from swiss_ai_hub.core.persistence.rag.datalake.entities.namespace_entity import NamespaceEntity


class UserScopedRetrievers:
    """Narrows a run's retrievers to the collections the asking user may read, by the rules the knowledge UI uses.

    A profile is checked once, against whoever saved it, so a user with narrower access would otherwise get
    answers from collections they cannot open. A retriever reading a whole database stays whole only for a user
    who may read all of it; for anyone else it falls back to the namespaces they may read, which is why the
    database's current namespaces are looked up. A run started with a scoped API token is narrowed to that scope
    even when the profile does not restrict retrieval to the user (`narrowing_checker`).
    """

    @staticmethod
    def narrowing_checker(access: AccessChecker | None, restrict_to_user_access: bool) -> AccessChecker | None:
        """The rules a profile's retrieval is narrowed by: the user's whole access when the profile restricts
        retrieval to it, otherwise only the scope of the API token that started the run. None narrows nothing."""
        if access is None:
            return None
        return access if restrict_to_user_access else access.scope_only()

    @staticmethod
    async def narrow_to_token_scope(
        retriever: KnowledgeRetrieverConfig, access: AccessChecker | None
    ) -> KnowledgeRetrieverConfig | None:
        """A single retriever narrowed to the scope of the API token that started the run, not to the user's own
        access; None when the scope reaches none of its knowledge."""
        scope = UserScopedRetrievers.narrowing_checker(access, restrict_to_user_access=False)
        if scope is None:
            return retriever
        narrowed, _ = await UserScopedRetrievers.split_by_access([RetrievalRuntimeConfig.from_config(retriever)], scope)
        return narrowed[0].config if narrowed else None

    @staticmethod
    async def split_by_access(
        runtime_configs: list[RetrievalRuntimeConfig], access_checker: AccessChecker
    ) -> tuple[list[RetrievalRuntimeConfig], list[KnowledgeReference]]:
        """The narrowed retrievers and the collections they leave out, so a run can tell the user what it skipped."""
        return await asyncio.to_thread(
            UserScopedRetrievers.split, runtime_configs, access_checker, UserScopedRetrievers.namespaces_of
        )

    @staticmethod
    def split(
        runtime_configs: list[RetrievalRuntimeConfig],
        access_checker: AccessChecker,
        namespaces_of: Callable[[str], list[str]],
    ) -> tuple[list[RetrievalRuntimeConfig], list[KnowledgeReference]]:
        """One pass over the retrievers: each kept as far as the user may read it, and each collection it names that
        they may not, once. A retriever reading a whole database the user may read as a whole leaves nothing out."""
        restricted: list[RetrievalRuntimeConfig] = []
        refused: dict[tuple[str, str], KnowledgeReference] = {}
        for runtime_config in runtime_configs:
            vector_store = runtime_config.config.vector_store
            database = vector_store.collection_name
            if vector_store.all_namespaces and access_checker.has_access_to_all_knowledge_namespaces(database):
                restricted.append(runtime_config)
                continue
            candidates = namespaces_of(database) if vector_store.all_namespaces else vector_store.index_namespaces
            readable = []
            for namespace in candidates:
                if access_checker.has_access_to_knowledge_namespace(database, namespace):
                    readable.append(namespace)
                else:
                    refused[(database, namespace)] = KnowledgeReference(database=database, namespace=namespace)
            kept = UserScopedRetrievers._narrowed_to(runtime_config, readable)
            if kept is not None:
                restricted.append(kept)
        return restricted, list(refused.values())

    @staticmethod
    def _narrowed_to(runtime_config: RetrievalRuntimeConfig, readable: list[str]) -> RetrievalRuntimeConfig | None:
        vector_store = runtime_config.config.vector_store
        if not readable:
            return None
        if readable == vector_store.index_namespaces:
            return runtime_config
        narrowed_store = vector_store.model_copy(update={"index_namespaces": readable, "all_namespaces": False})
        narrowed_config = runtime_config.config.model_copy(update={"vector_store": narrowed_store})
        return runtime_config.model_copy(update={"config": narrowed_config})

    @staticmethod
    def readable_namespaces(
        access_checker: AccessChecker, namespaces_by_database: dict[str, list[str]]
    ) -> dict[str, list[str]]:
        """The namespaces the user may open, by database; a database left with none is dropped."""
        readable = {
            database: [ns for ns in namespaces if access_checker.has_access_to_knowledge_namespace(database, ns)]
            for database, namespaces in namespaces_by_database.items()
        }
        return {database: namespaces for database, namespaces in readable.items() if namespaces}

    @staticmethod
    def namespaces_of(database: str) -> list[str]:
        """The database's live namespaces; one being torn down is no longer offered to anyone."""
        try:
            bucket = BucketEntity.get_bucket_by_db_name(database)
        except DoesNotExist:
            return []
        return [
            namespace.namespace_name
            for namespace in NamespaceEntity.get_namespaces_by_bucket(str(bucket.id))
            if not namespace.deleting
        ]
