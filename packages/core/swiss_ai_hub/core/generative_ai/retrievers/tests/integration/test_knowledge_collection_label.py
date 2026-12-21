import uuid
from collections.abc import Iterator

import pytest
from mongoengine import connect, disconnect

from swiss_ai_hub.core.generative_ai.retrievers.knowledge_collection_label import KnowledgeCollectionLabel
from swiss_ai_hub.core.infrastructure.api.ai_hub_settings import AIHubSettings
from swiss_ai_hub.core.infrastructure.mongo.mongo_settings import MongoSettings
from swiss_ai_hub.core.persistence.i18n.locale_string_entity import LocaleStringEntity
from swiss_ai_hub.core.persistence.rag.datalake.entities.bucket_entity import BucketEntity
from swiss_ai_hub.core.persistence.rag.datalake.entities.namespace_entity import NamespaceEntity

pytestmark = pytest.mark.integration

_RUN = uuid.uuid4().hex[:8]
_BUCKET = f"labelbucket{_RUN}"
_DB_NAME = f"labelvec{_RUN}"


@pytest.fixture(autouse=True)
def knowledge() -> Iterator[None]:
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
        uuidRepresentation="standard",
    )
    bucket = BucketEntity.create_bucket(
        _BUCKET, db_name=_DB_NAME, name=LocaleStringEntity(en="Sample Knowledge", de="Beispielwissen")
    )
    named = NamespaceEntity.create_namespace(
        str(bucket.id),
        "restricted-docs",
        display_name=LocaleStringEntity(en="Restricted Docs", de="Gesperrte Dokumente"),
    )
    unnamed = NamespaceEntity.create_namespace(str(bucket.id), "plain")
    yield
    named.delete()
    unnamed.delete()
    bucket.delete()
    disconnect()


def test_a_database_is_named_in_the_readers_language() -> None:
    assert KnowledgeCollectionLabel.database_name(_DB_NAME, "de") == "Beispielwissen"


def test_a_database_named_by_its_bucket_is_found_too() -> None:
    assert KnowledgeCollectionLabel.database_name(_BUCKET, "en") == "Sample Knowledge"


def test_a_collection_is_named_by_its_display_name() -> None:
    assert KnowledgeCollectionLabel.collection_name(_DB_NAME, "restricted-docs", "en") == "Restricted Docs"


def test_a_collection_without_a_display_name_keeps_its_identifier() -> None:
    assert KnowledgeCollectionLabel.collection_name(_DB_NAME, "plain", "en") == "plain"


def test_unknown_knowledge_keeps_its_identifiers() -> None:
    assert KnowledgeCollectionLabel.database_name(f"gone{_RUN}", "en") == f"gone{_RUN}"
    assert KnowledgeCollectionLabel.collection_name(f"gone{_RUN}", "missing", "en") == "missing"
