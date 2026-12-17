import asyncio
import functools
import json
from typing import Annotated

from botocore.exceptions import ClientError
from mypy_boto3_s3 import S3Client

from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.events.agent.user.user_uploaded_file import UserUploadedFile
from swiss_ai_hub.core.generative_ai.document.accessor.s3_anonymous_file_access_service import (
    S3AnonymousFileAccessService,
)
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_record import RecordValue
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_table_csv import ExtractedTableCsv
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_table_file import ExtractedTableFile
from swiss_ai_hub.core.infrastructure.s3.use_s3 import create_s3_client, create_s3_service

# Under the shared agent-files bucket and its expiry: a table is a result to download, not a record to keep.
_PREFIX = "record-extraction"
_NOT_FOUND = {"404", "NoSuchKey", "NotFound"}
_SAFE_FILENAME = str.maketrans({"/": "_", "\\": "_", '"': "_"})
# S3 user metadata, which object storage returns with lower-case keys.
_OWNER_USER = "aihub-user-id"
_OWNER_TENANT = "aihub-tenant-id"


class ExtractionFileStore:
    """Keeps the rows and tables of record extractions in object storage, so events carry a reference instead.

    A document's rows can be many and long (whole contract clauses), and a table holds every document's; inside events
    they hit the message broker's size limit and are copied into the event store and every trace. Here each document's
    rows are one JSON object and the assembled table one CSV, under the extraction's id in the agent-files bucket.
    """

    TABLES_BUCKET = UserUploadedFile.AGENT_FILES_BUCKET

    @staticmethod
    async def put_rows(
        extraction_id: Annotated[str, "The extraction the rows belong to"],
        request_id: Annotated[str, "The document request they answer, unique within the extraction"],
        rows: Annotated[list[dict[str, RecordValue]], "Field name to value, one entry per record"],
    ) -> str:
        key = f"{_PREFIX}/{extraction_id}/rows/{request_id}.json"
        body = json.dumps(rows, ensure_ascii=False).encode("utf-8")
        await asyncio.to_thread(
            ExtractionFileStore._client().put_object,
            Bucket=ExtractionFileStore.TABLES_BUCKET,
            Key=key,
            Body=body,
            ContentType="application/json",
        )
        return key

    @staticmethod
    async def rows(key: Annotated[str, "A key `put_rows` returned"]) -> list[dict[str, RecordValue]]:
        response = await asyncio.to_thread(
            ExtractionFileStore._client().get_object, Bucket=ExtractionFileStore.TABLES_BUCKET, Key=key
        )
        return json.loads(await asyncio.to_thread(response["Body"].read))

    @staticmethod
    async def put_table(
        extraction_id: Annotated[str, "The extraction the table answers"],
        filename: Annotated[str, "The name the file is downloaded under"],
        columns: Annotated[list[str], "The header"],
        rows: Annotated[list[list[RecordValue]], "Every row, cells in column order"],
        owner: Annotated[UserIdentity | None, "Whom the table was extracted for; none for a run without a user"] = None,
    ) -> ExtractedTableFile:
        """The owner is stored with the table: a reference names no one, so a table handed from one run to another is
        taken only by a run of the same user and tenant (`owned_by`)."""
        name = filename.translate(_SAFE_FILENAME)
        body = ExtractedTableCsv.encode(columns, rows)
        table = ExtractedTableFile(
            bucket=ExtractionFileStore.TABLES_BUCKET,
            key=f"{_PREFIX}/{extraction_id}/{name}",
            filename=name,
            size=len(body),
            row_count=len(rows),
        )
        await asyncio.to_thread(
            ExtractionFileStore._client().put_object,
            Bucket=table.bucket,
            Key=table.key,
            Body=body,
            ContentType=table.content_type,
            ContentDisposition=f'attachment; filename="{name}"',
            Metadata=ExtractionFileStore._owner_metadata(owner),
        )
        return table

    @staticmethod
    async def owned_by(
        table: ExtractedTableFile, user: Annotated[UserIdentity, "The user a run would take the table for"]
    ) -> bool | None:
        """Whether the table was stored for this user in their acting tenant; None once the bucket's expiry removed it.
        A table stored without an owner, or outside the extraction tables, belongs to no one. An empty tenant reads as
        a missing one, since an S3 store may drop metadata whose value is empty."""
        if not ExtractionFileStore.holds(table):
            return False
        try:
            response = await asyncio.to_thread(
                ExtractionFileStore._client().head_object, Bucket=table.bucket, Key=table.key
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in _NOT_FOUND:
                return None
            raise
        stored = {key.lower(): value for key, value in (response.get("Metadata") or {}).items()}
        owner = ExtractionFileStore._owner_metadata(user)
        return stored.get(_OWNER_USER) == owner[_OWNER_USER] and stored.get(_OWNER_TENANT, "") == owner[_OWNER_TENANT]

    @staticmethod
    async def read_table(table: ExtractedTableFile) -> tuple[list[str], list[list[str]]] | None:
        """The header and rows of a stored table, for code that computes over every row; None once the bucket's
        expiry removed it."""
        try:
            response = await asyncio.to_thread(
                ExtractionFileStore._client().get_object, Bucket=table.bucket, Key=table.key
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in _NOT_FOUND:
                return None
            raise
        return ExtractedTableCsv.decode(await asyncio.to_thread(response["Body"].read))

    @staticmethod
    def holds(table: ExtractedTableFile) -> bool:
        """Whether the file is an extraction's table: the bucket also holds uploads and sandbox files, which a
        reference read from an event must never get a download link to."""
        return table.bucket == ExtractionFileStore.TABLES_BUCKET and table.key.startswith(f"{_PREFIX}/")

    @staticmethod
    async def exists(table: ExtractedTableFile) -> bool:
        """False once the bucket's expiry removed the file, so a download can say so instead of failing."""
        try:
            await asyncio.to_thread(ExtractionFileStore._client().head_object, Bucket=table.bucket, Key=table.key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in _NOT_FOUND:
                return False
            raise
        return True

    @staticmethod
    def download_url(
        table: ExtractedTableFile, lifetime_hours: Annotated[int, "How long the link works, at most 168"] = 24
    ) -> str:
        """A presigned link on the public endpoint that downloads the file under its name; whoever holds it can use it
        until it expires, so it is only ever handed to someone allowed to see the table."""
        return ExtractionFileStore._service().generate_sas_url(
            table.bucket,
            table.key,
            lifetime_hours=lifetime_hours,
            response_content_disposition=f'attachment; filename="{table.filename}"',
        )

    @staticmethod
    def _owner_metadata(owner: UserIdentity | None) -> dict[str, str]:
        if owner is None:
            return {}
        tenant = owner.acting_within_tenant.id if owner.acting_within_tenant else ""
        return {_OWNER_USER: owner.id, _OWNER_TENANT: tenant}

    @staticmethod
    @functools.cache
    def _client() -> S3Client:
        """One client per process: an extraction writes and reads one object per document, and a client is slow to
        build. boto3 clients are safe to share between threads."""
        return create_s3_client()

    @staticmethod
    @functools.cache
    def _service() -> S3AnonymousFileAccessService:
        return create_s3_service()
