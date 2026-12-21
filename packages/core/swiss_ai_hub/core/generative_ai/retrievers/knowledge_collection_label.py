from mongoengine import DoesNotExist

from swiss_ai_hub.core.events.agent.user.knowledge_reference import KnowledgeReference
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler
from swiss_ai_hub.core.persistence.i18n.locale_string_entity import LocaleStringEntity
from swiss_ai_hub.core.persistence.rag.datalake.entities.bucket_entity import BucketEntity
from swiss_ai_hub.core.persistence.rag.datalake.entities.namespace_entity import NamespaceEntity


class KnowledgeCollectionLabel:
    """How a knowledge collection is named to users: "Database / Collection", since collection names repeat across
    databases. Chat clients list collections under this label and agents name them by it."""

    @staticmethod
    def of(bucket: BucketEntity, namespace: NamespaceEntity, locale: str) -> str:
        handler = LocaleHandler(locale)
        database = KnowledgeCollectionLabel._text(handler, bucket.name) or bucket.db_name
        collection = KnowledgeCollectionLabel._text(handler, namespace.display_name) or namespace.namespace_name
        return f"{database} / {collection}"

    @staticmethod
    def of_reference(reference: KnowledgeReference, locale: str) -> str:
        """The label of a referenced collection; one that no longer exists is named by its identifiers."""
        try:
            bucket = BucketEntity.get_bucket_by_db_name(reference.database)
            namespace = NamespaceEntity.get_namespace_by_bucket_and_name(str(bucket.id), reference.namespace)
        except DoesNotExist:
            return f"{reference.database} / {reference.namespace}"
        return KnowledgeCollectionLabel.of(bucket, namespace, locale)

    @staticmethod
    def database_name(database: str, locale: str) -> str:
        """The name users know a database by; one that cannot be found is named by its identifier."""
        bucket = KnowledgeCollectionLabel._bucket(database)
        if bucket is None:
            return database
        return KnowledgeCollectionLabel._text(LocaleHandler(locale), bucket.name) or database

    @staticmethod
    def collection_name(database: str, namespace: str, locale: str) -> str:
        """The name users know a collection by, without its database; unknown collections keep their identifier."""
        bucket = KnowledgeCollectionLabel._bucket(database)
        if bucket is None:
            return namespace
        try:
            entity = NamespaceEntity.get_namespace_by_bucket_and_name(str(bucket.id), namespace)
        except DoesNotExist:
            return namespace
        return KnowledgeCollectionLabel._text(LocaleHandler(locale), entity.display_name) or namespace

    @staticmethod
    def _bucket(database: str) -> BucketEntity | None:
        """Form values name a database by its vector collection name or, in older pickers, by its bucket name."""
        for lookup in (BucketEntity.get_bucket_by_db_name, BucketEntity.get_bucket_by_bucket_name):
            try:
                return lookup(database)
            except DoesNotExist:
                continue
        return None

    @staticmethod
    def _text(handler: LocaleHandler, value: LocaleStringEntity | None) -> str:
        return (handler.extract(value) or "") if value else ""
