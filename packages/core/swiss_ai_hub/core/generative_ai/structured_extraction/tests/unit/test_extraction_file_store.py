import io
import json
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ClientError

from swiss_ai_hub.core.auth.identity.tenant_identity import TenantIdentity
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_table_csv import ExtractedTableCsv
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_table_file import ExtractedTableFile
from swiss_ai_hub.core.generative_ai.structured_extraction.extraction_file_store import ExtractionFileStore

pytestmark = pytest.mark.unit

STORE = "swiss_ai_hub.core.generative_ai.structured_extraction.extraction_file_store"


class _S3:
    """A boto3 client in memory: what was put, and the response to every get."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], dict[str, Any]] = {}
        self.head_object = MagicMock()

    def put_object(self, **kwargs: Any) -> None:
        self.objects[(kwargs["Bucket"], kwargs["Key"])] = kwargs

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803 - boto3's own argument names
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)]["Body"])}


@pytest.fixture
def s3() -> Any:
    client = _S3()
    with patch(f"{STORE}.ExtractionFileStore._client", return_value=client):
        yield client


def _table(**fields: Any) -> ExtractedTableFile:
    return ExtractedTableFile(
        **{"bucket": "agent-files", "key": "record-extraction/x1/t.csv", "filename": "t.csv", "size": 1, "row_count": 1}
        | fields
    )


@pytest.mark.asyncio
async def test_rows_round_trip_under_the_extractions_key(s3: _S3):
    rows = [{"item": "Gerät ü", "amount": 1.5, "unit": None, "ok": True}, {"item": "Kabel", "amount": 2}]

    key = await ExtractionFileStore.put_rows("x1", "req-1", rows)

    assert key == "record-extraction/x1/rows/req-1.json"
    stored = s3.objects[(ExtractionFileStore.TABLES_BUCKET, key)]
    assert stored["ContentType"] == "application/json"
    assert "Gerät ü".encode() in stored["Body"]
    assert json.loads(stored["Body"]) == rows
    assert await ExtractionFileStore.rows(key) == rows


@pytest.mark.asyncio
async def test_a_table_is_stored_as_csv_with_its_reference(s3: _S3):
    columns, rows = ["Path", "Amount"], [["a.pdf", 1], ["b.pdf", 2.5]]

    table = await ExtractionFileStore.put_table("x1", "table-x1.csv", columns, rows)

    body = ExtractedTableCsv.encode(columns, rows)
    assert table == ExtractedTableFile(
        bucket=ExtractionFileStore.TABLES_BUCKET,
        key="record-extraction/x1/table-x1.csv",
        filename="table-x1.csv",
        size=len(body),
        row_count=2,
    )
    stored = s3.objects[(table.bucket, table.key)]
    assert stored["Body"] == body
    assert stored["ContentType"] == "text/csv; charset=utf-8"
    assert stored["ContentDisposition"] == 'attachment; filename="table-x1.csv"'


@pytest.mark.asyncio
async def test_a_filename_cannot_leave_its_folder_or_break_the_disposition(s3: _S3):
    table = await ExtractionFileStore.put_table("x1", 'a/../b\\c"d.csv', ["a"], [])

    assert table.filename == "a_.._b_c_d.csv"
    assert table.key == "record-extraction/x1/a_.._b_c_d.csv"
    assert table.row_count == 0
    assert s3.objects[(table.bucket, table.key)]["ContentDisposition"] == 'attachment; filename="a_.._b_c_d.csv"'


@pytest.mark.parametrize("code", ["404", "NoSuchKey", "NotFound"])
@pytest.mark.asyncio
async def test_a_file_the_bucket_expired_does_not_exist(s3: _S3, code: str):
    s3.head_object.side_effect = ClientError({"Error": {"Code": code}}, "HeadObject")

    assert await ExtractionFileStore.exists(_table()) is False


@pytest.mark.asyncio
async def test_a_stored_file_exists(s3: _S3):
    assert await ExtractionFileStore.exists(_table()) is True
    s3.head_object.assert_called_once_with(Bucket="agent-files", Key="record-extraction/x1/t.csv")


@pytest.mark.asyncio
async def test_any_other_storage_error_is_raised(s3: _S3):
    s3.head_object.side_effect = ClientError({"Error": {"Code": "AccessDenied"}}, "HeadObject")
    table = _table()

    with pytest.raises(ClientError):
        await ExtractionFileStore.exists(table)


def test_the_download_link_names_the_file_as_an_attachment():
    service = MagicMock()
    service.generate_sas_url.return_value = "https://s3.example/t.csv?signed"
    with patch(f"{STORE}.ExtractionFileStore._service", return_value=service):
        url = ExtractionFileStore.download_url(_table(filename="table-x1.csv"), lifetime_hours=2)

    assert url == "https://s3.example/t.csv?signed"
    service.generate_sas_url.assert_called_once_with(
        "agent-files",
        "record-extraction/x1/t.csv",
        lifetime_hours=2,
        response_content_disposition='attachment; filename="table-x1.csv"',
    )


def test_a_reference_refuses_a_filename_with_a_path():
    with pytest.raises(ValueError):
        _table(filename="a/b.csv")


@pytest.mark.asyncio
async def test_a_stored_table_is_read_back_as_its_cells(s3: _S3):
    table = await ExtractionFileStore.put_table("x1", "t.csv", ["Item", "Amount"], [["=x", 1.5]])

    assert await ExtractionFileStore.read_table(table) == (["Item", "Amount"], [["=x", "1.5"]])


@pytest.mark.asyncio
async def test_a_table_the_bucket_expired_reads_as_none(s3: _S3):
    s3.get_object = MagicMock(side_effect=ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject"))

    assert await ExtractionFileStore.read_table(_table()) is None


def _user(user_id: str = "u1", tenant_id: str | None = "t1") -> UserIdentity:
    tenant = TenantIdentity(id=tenant_id, name="Tenant", access_rules=[]) if tenant_id else None
    return UserIdentity(id=user_id, name="User", email="u@example.com", roles=[], acting_within_tenant=tenant)


@pytest.mark.asyncio
async def test_a_table_is_stored_with_its_owner(s3: _S3):
    table = await ExtractionFileStore.put_table("x1", "t.csv", ["a"], [[1]], owner=_user())

    assert s3.objects[(table.bucket, table.key)]["Metadata"] == {"aihub-user-id": "u1", "aihub-tenant-id": "t1"}


@pytest.mark.asyncio
async def test_a_table_of_a_run_without_a_user_has_no_owner(s3: _S3):
    table = await ExtractionFileStore.put_table("x1", "t.csv", ["a"], [[1]])

    assert s3.objects[(table.bucket, table.key)]["Metadata"] == {}


@pytest.mark.parametrize(
    ("metadata", "owned"),
    [
        ({"aihub-user-id": "u1", "aihub-tenant-id": "t1"}, True),
        ({"Aihub-User-Id": "u1", "Aihub-Tenant-Id": "t1"}, True),
        ({"aihub-user-id": "u2", "aihub-tenant-id": "t1"}, False),
        ({"aihub-user-id": "u1", "aihub-tenant-id": "t2"}, False),
        ({}, False),
    ],
)
@pytest.mark.asyncio
async def test_a_table_belongs_only_to_its_user_in_their_tenant(s3: _S3, metadata: dict[str, str], owned: bool):
    s3.head_object.return_value = {"Metadata": metadata}

    assert await ExtractionFileStore.owned_by(_table(), _user()) is owned


@pytest.mark.parametrize(
    "metadata", [{"aihub-user-id": "u1", "aihub-tenant-id": ""}, {"aihub-user-id": "u1"}], ids=["kept", "dropped"]
)
@pytest.mark.asyncio
async def test_a_user_without_a_tenant_owns_a_table_whose_empty_tenant_the_store_kept_or_dropped(
    s3: _S3, metadata: dict[str, str]
):
    s3.head_object.return_value = {"Metadata": metadata}

    assert await ExtractionFileStore.owned_by(_table(), _user(tenant_id=None)) is True


@pytest.mark.asyncio
async def test_a_table_without_a_tenant_is_not_owned_within_a_tenant(s3: _S3):
    s3.head_object.return_value = {"Metadata": {"aihub-user-id": "u1"}}

    assert await ExtractionFileStore.owned_by(_table(), _user()) is False


@pytest.mark.asyncio
async def test_an_expired_table_has_no_owner_to_check(s3: _S3):
    s3.head_object.side_effect = ClientError({"Error": {"Code": "NoSuchKey"}}, "HeadObject")

    assert await ExtractionFileStore.owned_by(_table(), _user()) is None


@pytest.mark.asyncio
async def test_a_reference_to_another_object_belongs_to_no_one(s3: _S3):
    assert await ExtractionFileStore.owned_by(_table(key="uploads/secret.pdf"), _user()) is False
    s3.head_object.assert_not_called()
