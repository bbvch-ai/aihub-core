"""A document MinerU is still parsing, or cannot open, must not reach MinerU again through the op's retry policy."""

from unittest.mock import AsyncMock, Mock

import pytest
from dagster import Failure, build_op_context
from swiss_ai_hub.core.generative_ai import MineruNoAnswerError, MineruRequestError, MineruTransientError

from swiss_ai_hub.pipeline.ops.data_lake.parse_document_from_data_lake import parse_document_from_data_lake
from swiss_ai_hub.pipeline.types.data_lake_file import DataLakeFile
from swiss_ai_hub.pipeline.types.ref_doc_document import RefDocDocument

_URI = "s3://contracts/a.pdf"


def make_data_lake_file() -> DataLakeFile:
    return DataLakeFile(
        name="a.pdf",
        namespace="contracts",
        filetype="pdf",
        uri=_URI,
        size=1,
        content_type="application/pdf",
        owner="owner",
        hash="hash",
        created=0,
        updated=0,
        metadata={},
    )


async def parse(reader_error: Exception) -> RefDocDocument:
    reader = Mock(aload_data=AsyncMock(side_effect=reader_error))
    document_parser = Mock(include_images=False)
    document_parser.get_document_parser_for_filetype.return_value = reader
    context = build_op_context(resources={"data_lake_file_system": Mock(), "document_parser": document_parser})
    return await parse_document_from_data_lake(context, make_data_lake_file())


class TestParseDocumentFromDataLake:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "reader_error",
        [
            MineruNoAnswerError(f"MinerU did not answer within 600s for {_URI}"),
            MineruRequestError(f"MinerU could not open {_URI}: Failed to load document (PDFium: Data format error)."),
        ],
        ids=["mineru-still-parsing", "unreadable-pdf"],
    )
    async def test_fails_without_a_retry(self, reader_error: Exception) -> None:
        with pytest.raises(Failure) as failure:
            await parse(reader_error)

        assert failure.value.allow_retries is False
        assert failure.value.__cause__ is reader_error
        assert failure.value.description == str(reader_error)

    @pytest.mark.asyncio
    async def test_leaves_a_failed_parse_task_to_the_retry_policy(self) -> None:
        failed_parse_task = MineruTransientError("MinerU API request failed with status 409: Task execution failed")

        with pytest.raises(MineruTransientError) as raised:
            await parse(failed_parse_task)

        assert raised.value is failed_parse_task
