"""A profile picks its one document type from the types its collections hold, with how many documents hold each
(#573, step 7)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from swiss_ai_hub.core.generative_ai import BucketNamespacePair

from swiss_ai_hub.api.routes.knowledge.document_type_count_service import DocumentTypeCountService
from swiss_ai_hub.api.routes.knowledge.dto.document_type_count_dto import DocumentTypeCountDTO

_READER = "swiss_ai_hub.api.routes.knowledge.document_type_count_service.KnowledgeDocumentReader.list_documents"
LEGAL = BucketNamespacePair(bucket_name="docs", namespace_name="legal")
SECRET = BucketNamespacePair(bucket_name="docs", namespace_name="secret")


def _listing(*types: str | None) -> MagicMock:
    return MagicMock(documents=[MagicMock(document_type=kind) for kind in types])


def _access(*readable: BucketNamespacePair) -> MagicMock:
    access = MagicMock()
    access.has_access_to_knowledge_namespace.side_effect = lambda database, namespace: any(
        pair.bucket_name == database and pair.namespace_name == namespace for pair in readable
    )
    return access


@pytest.mark.asyncio
async def test_the_types_are_counted_most_first_and_the_untyped_last():
    listing = _listing("invoice", "contract", "invoice", None, "other", "no_longer_a_type", "credit_note", "invoice")
    with patch(_READER, AsyncMock(return_value=listing)):
        counts = await DocumentTypeCountService.counts([LEGAL], _access(LEGAL))

    assert counts == [
        DocumentTypeCountDTO(document_type="invoice", count=3),
        DocumentTypeCountDTO(document_type="contract", count=1),
        DocumentTypeCountDTO(document_type="credit_note", count=1),
        DocumentTypeCountDTO(document_type=None, count=3),
    ]


@pytest.mark.asyncio
async def test_only_collections_the_user_may_read_are_counted():
    reader = AsyncMock(return_value=_listing("invoice"))
    with patch(_READER, reader):
        await DocumentTypeCountService.counts([LEGAL, SECRET], _access(LEGAL))

    assert reader.call_args.args[0] == [LEGAL]


@pytest.mark.asyncio
async def test_nothing_readable_lists_nothing():
    reader = AsyncMock()
    with patch(_READER, reader):
        assert await DocumentTypeCountService.counts([SECRET], _access()) == []

    reader.assert_not_called()
