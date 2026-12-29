import asyncio
from typing import Annotated

from botocore.exceptions import ClientError

from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_collection_resolver import (
    KnowledgeCollectionResolver,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_not_found_error import (
    KnowledgeDocumentNotFoundError,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_original import KnowledgeDocumentOriginal
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_summary import KnowledgeDocumentSummary
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
from swiss_ai_hub.core.infrastructure.s3.use_s3 import create_s3_client
from swiss_ai_hub.core.persistence.rag.datalake.entities.source_pipeline_type import SourcePipelineType

_NOT_FOUND = frozenset({"404", "NoSuchKey", "NotFound"})
_RECORD_EXTENSION = "md"


class KnowledgeDocumentOriginals:
    """The original files of knowledge documents, for work their parsed text cannot serve, such as a workbook's sheets.

    The same trust rule as `KnowledgeDocumentReader` applies: a document must come from a listing or selection made for
    the asking user, never from a model's arguments, since nothing here checks access again.
    """

    @staticmethod
    @trace_fn
    async def find(
        document: Annotated[KnowledgeDocumentSummary, "A document as a listing made for the asking user returned it"],
    ) -> KnowledgeDocumentOriginal | None:
        """The stored original; None when there is none.

        A record of a structured source, such as a Jira ticket, has none: the markdown stored for it is what the
        source's fields were rendered to. Files such a source offers next to its records are stored as they are.
        """
        resolved = await asyncio.to_thread(KnowledgeCollectionResolver.resolve, document.collection)
        if resolved.source_pipeline == SourcePipelineType.STRUCTURED and document.file_type == _RECORD_EXTENSION:
            return None
        bucket = document.collection.bucket_name
        key = resolved.key_for(document.path)
        try:
            head = await asyncio.to_thread(create_s3_client().head_object, Bucket=bucket, Key=key)
        except ClientError as error:
            if error.response["Error"]["Code"] in _NOT_FOUND:
                return None
            raise
        return KnowledgeDocumentOriginal(bucket=bucket, key=key, size=head["ContentLength"], version=head["ETag"])

    @staticmethod
    @trace_fn
    async def download(original: KnowledgeDocumentOriginal) -> bytes:
        return await asyncio.to_thread(KnowledgeDocumentOriginals._read, original)

    @staticmethod
    def _read(original: KnowledgeDocumentOriginal) -> bytes:
        try:
            return create_s3_client().get_object(Bucket=original.bucket, Key=original.key)["Body"].read()
        except ClientError as error:
            if error.response["Error"]["Code"] in _NOT_FOUND:
                raise KnowledgeDocumentNotFoundError(original.key, []) from error
            raise
