"""The original of a knowledge document is the stored file it was ingested from, and a structured source's record has
none."""

from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ClientError

from swiss_ai_hub.core.generative_ai.knowledge_documents import knowledge_document_originals
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_collection_resolver import (
    KnowledgeCollectionResolver,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_not_found_error import (
    KnowledgeDocumentNotFoundError,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_originals import KnowledgeDocumentOriginals
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_summary import KnowledgeDocumentSummary
from swiss_ai_hub.core.generative_ai.knowledge_documents.resolved_knowledge_collection import (
    ResolvedKnowledgeCollection,
)
from swiss_ai_hub.core.generative_ai.retrievers.bucket_namespace_pair import BucketNamespacePair

pytestmark = pytest.mark.unit

FINANCE = BucketNamespacePair(bucket_name="kb", namespace_name="finance")


def _document(path: str) -> KnowledgeDocumentSummary:
    filename = path.rsplit("/", 1)[-1]
    return KnowledgeDocumentSummary(
        id="d1",
        collection=FINANCE,
        path=path,
        filename=filename,
        title=filename,
        file_type=filename.rsplit(".", 1)[-1],
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "no"}}, "HeadObject")


@pytest.fixture
def s3() -> Any:
    client = MagicMock()
    client.head_object.return_value = {"ContentLength": 4, "ETag": '"abc"'}
    client.get_object.return_value = {"Body": MagicMock(read=MagicMock(return_value=b"rows"))}
    with patch.object(knowledge_document_originals, "create_s3_client", return_value=client):
        yield client


def _resolving_to(source: str | None) -> Any:
    resolved = ResolvedKnowledgeCollection(
        collection=FINANCE, db_name="kb", folder_name="Finanzen", source_pipeline=source
    )
    return patch.object(KnowledgeCollectionResolver, "resolve", return_value=resolved)


@pytest.mark.asyncio
async def test_the_original_is_found_under_the_collections_folder_and_downloaded(s3: MagicMock) -> None:
    with _resolving_to("rclone"):
        original = await KnowledgeDocumentOriginals.find(_document("2026/sales.xlsx"))

    assert original is not None
    assert (original.bucket, original.key, original.size) == ("kb", "Finanzen/2026/sales.xlsx", 4)
    assert await KnowledgeDocumentOriginals.download(original) == b"rows"
    s3.get_object.assert_called_once_with(Bucket="kb", Key="Finanzen/2026/sales.xlsx")


@pytest.mark.asyncio
async def test_a_structured_sources_record_has_no_original(s3: MagicMock) -> None:
    with _resolving_to("structured"):
        assert await KnowledgeDocumentOriginals.find(_document("AIH-1/ticket.md")) is None

    s3.head_object.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(("source", "path"), [("structured", "AIH-1/costs.xlsx"), (None, "notes.md")])
async def test_an_attachment_of_a_record_and_an_uploaded_markdown_file_have_one(
    s3: MagicMock, source: str | None, path: str
) -> None:
    with _resolving_to(source):
        assert await KnowledgeDocumentOriginals.find(_document(path)) is not None


@pytest.mark.asyncio
async def test_a_file_gone_from_storage_has_no_original(s3: MagicMock) -> None:
    s3.head_object.side_effect = _client_error("404")

    with _resolving_to(None):
        assert await KnowledgeDocumentOriginals.find(_document("sales.xlsx")) is None


@pytest.mark.asyncio
async def test_refused_storage_access_is_not_taken_for_a_missing_file(s3: MagicMock) -> None:
    s3.head_object.side_effect = _client_error("403")

    document = _document("sales.xlsx")
    with _resolving_to(None), pytest.raises(ClientError):
        await KnowledgeDocumentOriginals.find(document)


@pytest.mark.asyncio
async def test_a_file_removed_since_it_was_found_is_a_missing_document(s3: MagicMock) -> None:
    with _resolving_to(None):
        original = await KnowledgeDocumentOriginals.find(_document("sales.xlsx"))
    s3.get_object.side_effect = _client_error("NoSuchKey")

    with pytest.raises(KnowledgeDocumentNotFoundError):
        await KnowledgeDocumentOriginals.download(original)
