import asyncio
import json
import logging
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from pydantic import ValidationError
from pypdf import PdfWriter
from tenacity import wait_none

from swiss_ai_hub.core.generative_ai.document.loaders.document_intelligence_loader import PAGE_BREAK
from swiss_ai_hub.core.generative_ai.document.loaders.mineru_file_result import MineruFileResult
from swiss_ai_hub.core.generative_ai.document.loaders.mineru_loader import (
    MineruLoader,
    MineruNoAnswerError,
    MineruParseResponse,
    MineruRequestError,
    MineruTransientError,
)
from swiss_ai_hub.core.generative_ai.document.loaders.mineru_parse_cache import MineruParseCache
from swiss_ai_hub.core.persistence.rag.vectors.node_metadata import NUMBER_OF_PAGES

FILENAME = "document.pdf"
STEM = "document"


def make_pdf(num_pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=72, height=72)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def make_response(
    md: str,
    num_pages: int,
    images: dict[str, str] | None = None,
    stem: str = STEM,
) -> MineruParseResponse:
    return MineruParseResponse(
        backend="vlm-http-client",
        version="3.4.5",
        results={
            stem: {
                "md_content": md,
                "middle_json": json.dumps({"pdf_info": [{}] * num_pages}),
                "images": images or {},
            }
        },
    )


def fast_retry_kwargs(loader: MineruLoader) -> dict:
    kwargs = MineruLoader._retry_kwargs(loader)
    kwargs["wait"] = wait_none()
    return kwargs


@pytest.fixture(autouse=True)
def in_memory_parse_cache(monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    store: dict[str, bytes] = {}
    monkeypatch.setattr(MineruParseCache, "_read_object", lambda self, key: store.get(key))
    monkeypatch.setattr(MineruParseCache, "_write_object", lambda self, key, content: store.__setitem__(key, content))
    return store


@pytest.fixture
def loader(monkeypatch: pytest.MonkeyPatch) -> MineruLoader:
    monkeypatch.setenv("MINERU_PAGE_BATCH_SIZE", "2")
    monkeypatch.setenv("MINERU_MAX_CONCURRENT_BATCH_REQUESTS", "2")
    return MineruLoader()


class TestPageProbe:
    def test_count_pdf_pages(self):
        assert MineruLoader._count_pdf_pages(make_pdf(5)) == 5

    def test_page_ranges_exact_multiple(self):
        assert MineruLoader._page_ranges(50, 25) == [(0, 24), (25, 49)]

    def test_page_ranges_with_remainder(self):
        assert MineruLoader._page_ranges(51, 25) == [(0, 24), (25, 49), (50, 50)]

    def test_page_ranges_single_batch(self):
        assert MineruLoader._page_ranges(10, 25) == [(0, 9)]

    def test_page_ranges_zero_pages(self):
        assert MineruLoader._page_ranges(0, 25) == []


class TestMergeResults:
    def test_merges_markdown_pages_and_images(self):
        results = [
            MineruFileResult(
                backend="vlm-http-client", version="3.4.5", md_content="first", num_pages=2, images={"a.jpg": "1"}
            ),
            MineruFileResult(
                backend="vlm-http-client", version="3.4.5", md_content="", num_pages=2, images={"b.jpg": "2"}
            ),
            MineruFileResult(
                backend="vlm-http-client", version="3.4.5", md_content="last", num_pages=1, images={"a.jpg": "1"}
            ),
        ]

        merged = MineruLoader._merge_results(results)

        assert merged.md_content == f"first\n\n{PAGE_BREAK}\n\n{PAGE_BREAK}\n\nlast"
        assert merged.num_pages == 5
        assert merged.images == {"a.jpg": "1", "b.jpg": "2"}
        assert merged.backend == "vlm-http-client"
        assert merged.version == "3.4.5"


class TestExtractFileResult:
    def test_page_headers_and_footers_mineru_left_out_are_in_the_markdown(self):
        response = make_response("Rechnung # 501", 1)
        response.results[STEM]["content_list"] = json.dumps(
            [
                {"type": "text", "text": "Rechnung # 501", "page_idx": 0},
                {"type": "header", "text": "Bei Spiel GmbH", "page_idx": 0},
                {"type": "footer", "text": "UST-ID: DE136695976", "page_idx": 0},
            ]
        )

        result = MineruLoader._extract_file_result(response, FILENAME)

        assert result.md_content == "Bei Spiel GmbH\n\nRechnung # 501\n\nUST-ID: DE136695976"


class TestBatching:
    @pytest.mark.asyncio
    async def test_small_pdf_single_unbatched_request(self, loader: MineruLoader):
        mock = AsyncMock(return_value=make_response("content", 2))
        with patch.object(loader, "_execute_conversion", mock):
            documents = await loader.aload_data_from_bytes(make_pdf(2), FILENAME, embed_base64=True)

        assert mock.await_count == 1
        assert mock.await_args.args[3] is None
        assert mock.await_args.args[4] is None
        assert documents[0].text == f"content\n\n{PAGE_BREAK}"
        assert documents[0].metadata[NUMBER_OF_PAGES] == 2

    @pytest.mark.asyncio
    async def test_batch_size_zero_disables_batching(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("MINERU_PAGE_BATCH_SIZE", "0")
        loader = MineruLoader()
        mock = AsyncMock(return_value=make_response("content", 5))
        probe = MagicMock()
        with patch.object(loader, "_execute_conversion", mock), patch.object(loader, "_count_pdf_pages", probe):
            await loader.aload_data_from_bytes(make_pdf(5), FILENAME, embed_base64=True)

        assert mock.await_count == 1
        probe.assert_not_called()

    @pytest.mark.asyncio
    async def test_multi_batch_stitching_in_page_order(self, loader: MineruLoader):
        async def fake_execute(
            file_bytes: bytes,
            filename: str,
            include_images: bool,
            start_page_id: int | None = None,
            end_page_id: int | None = None,
        ) -> MineruParseResponse:
            return MineruParseResponse(
                backend="vlm-http-client",
                version="3.4.5",
                results={
                    STEM: {
                        "md_content": f"pages{start_page_id}-{end_page_id}",
                        "middle_json": json.dumps({"pdf_info": [{}] * (end_page_id - start_page_id + 1)}),
                        "images": {f"img{start_page_id}.jpg": "data"},
                    }
                },
            )

        mock = AsyncMock(side_effect=fake_execute)
        with patch.object(loader, "_execute_conversion", mock):
            documents = await loader.aload_data_from_bytes(make_pdf(5), FILENAME, embed_base64=True)

        assert mock.await_count == 3
        requested_ranges = sorted((call.args[3], call.args[4]) for call in mock.await_args_list)
        assert requested_ranges == [(0, 1), (2, 3), (4, 4)]
        assert documents[0].text == "\n\n".join(
            ["pages0-1", PAGE_BREAK, PAGE_BREAK, "pages2-3", PAGE_BREAK, PAGE_BREAK, "pages4-4"]
        )
        assert documents[0].metadata[NUMBER_OF_PAGES] == 5

    @pytest.mark.asyncio
    async def test_non_pdf_bypasses_batching(self, loader: MineruLoader):
        mock = AsyncMock(return_value=make_response("scan", 1, stem="scan"))
        probe = MagicMock()
        with patch.object(loader, "_execute_conversion", mock), patch.object(loader, "_count_pdf_pages", probe):
            await loader.aload_data_from_bytes(b"png-bytes", "scan.png", embed_base64=True)

        assert mock.await_count == 1
        assert mock.await_args.args[3] is None
        probe.assert_not_called()

    @pytest.mark.asyncio
    async def test_failed_batch_retries_independently(self, loader: MineruLoader):
        attempts_per_range: dict[int, int] = {}

        async def flaky_execute(
            file_bytes: bytes,
            filename: str,
            include_images: bool,
            start_page_id: int | None = None,
            end_page_id: int | None = None,
        ) -> MineruParseResponse:
            attempts_per_range[start_page_id] = attempts_per_range.get(start_page_id, 0) + 1
            if start_page_id == 2 and attempts_per_range[start_page_id] == 1:
                raise MineruTransientError("transient failure")
            return make_response(f"pages{start_page_id}", end_page_id - start_page_id + 1)

        with (
            patch.object(loader, "_execute_conversion", AsyncMock(side_effect=flaky_execute)),
            patch.object(loader, "_retry_kwargs", lambda: fast_retry_kwargs(loader)),
        ):
            documents = await loader.aload_data_from_bytes(make_pdf(5), FILENAME, embed_base64=True)

        assert attempts_per_range == {0: 1, 2: 2, 4: 1}
        assert documents[0].metadata[NUMBER_OF_PAGES] == 5

    @pytest.mark.asyncio
    async def test_concurrency_bounded_by_setting(self, loader: MineruLoader):
        in_flight = 0
        max_in_flight = 0

        async def tracking_execute(
            file_bytes: bytes,
            filename: str,
            include_images: bool,
            start_page_id: int | None = None,
            end_page_id: int | None = None,
        ) -> MineruParseResponse:
            nonlocal in_flight, max_in_flight
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            await asyncio.sleep(0.01)
            in_flight -= 1
            return make_response(f"pages{start_page_id}", end_page_id - start_page_id + 1)

        with patch.object(loader, "_execute_conversion", AsyncMock(side_effect=tracking_execute)):
            await loader.aload_data_from_bytes(make_pdf(12), FILENAME, embed_base64=True)

        assert max_in_flight <= 2

    @pytest.mark.asyncio
    async def test_corrupt_pdf_falls_back_to_unbatched(self, loader: MineruLoader):
        mock = AsyncMock(return_value=make_response("content", 1))
        with patch.object(loader, "_execute_conversion", mock):
            documents = await loader.aload_data_from_bytes(b"not a pdf", FILENAME, embed_base64=True)

        assert mock.await_count == 1
        assert mock.await_args.args[3] is None
        assert documents[0].text == "content"


class TestBatchFailurePropagation:
    @pytest.mark.asyncio
    async def test_batch_failure_replaces_exception_group(self, loader: MineruLoader):
        root_cause = httpx.ConnectError("connection refused")

        async def failing_execute(
            file_bytes: bytes,
            filename: str,
            include_images: bool,
            start_page_id: int | None = None,
            end_page_id: int | None = None,
        ) -> MineruParseResponse:
            if start_page_id == 2:
                raise MineruRequestError("MinerU API rejected the request with status 400") from root_cause
            return make_response(f"pages{start_page_id}", end_page_id - start_page_id + 1)

        pdf_bytes = make_pdf(5)

        with patch.object(loader, "_execute_conversion", AsyncMock(side_effect=failing_execute)):
            with pytest.raises(MineruRequestError, match="status 400") as error:
                await loader.aload_data_from_bytes(pdf_bytes, FILENAME, embed_base64=True)

        assert error.value.__cause__ is root_cause

    def test_unwraps_arbitrarily_nested_groups_and_reports_first_leaf(self, caplog: pytest.LogCaptureFixture):
        first = MineruRequestError("first batch")
        second = MineruTransientError("second batch")
        third = MineruTransientError("third batch")
        group = ExceptionGroup(
            "unhandled errors in a TaskGroup",
            [ExceptionGroup("outer", [ExceptionGroup("inner", [first, ExceptionGroup("deepest", [second])])]), third],
        )

        with caplog.at_level(logging.ERROR):
            assert MineruLoader._unwrap_batch_failure(group, FILENAME) is first

        assert f"3 page batches failed for {FILENAME}" in caplog.text
        assert "second batch" in caplog.text
        assert "third batch" in caplog.text

    def test_single_failure_is_not_logged(self, caplog: pytest.LogCaptureFixture):
        only = MineruTransientError("only batch")

        with caplog.at_level(logging.ERROR):
            assert MineruLoader._unwrap_batch_failure(ExceptionGroup("group", [only]), FILENAME) is only

        assert caplog.text == ""


class TestSettingsValidation:
    def test_zero_concurrency_rejected(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("MINERU_MAX_CONCURRENT_BATCH_REQUESTS", "0")
        with pytest.raises(ValidationError):
            MineruLoader()

    def test_negative_batch_size_rejected(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("MINERU_PAGE_BATCH_SIZE", "-1")
        with pytest.raises(ValidationError):
            MineruLoader()

    def test_zero_batch_size_allowed(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("MINERU_PAGE_BATCH_SIZE", "0")
        assert MineruLoader().config.PAGE_BATCH_SIZE == 0


class TestConversionDeadline:
    @pytest.fixture
    def slow_loader(self, monkeypatch: pytest.MonkeyPatch) -> MineruLoader:
        monkeypatch.setenv("MINERU_API_TIMEOUT", "1")
        monkeypatch.setenv("MINERU_PAGE_BATCH_SIZE", "2")
        monkeypatch.setenv("MINERU_MAX_CONCURRENT_BATCH_REQUESTS", "2")
        return MineruLoader()

    @staticmethod
    async def hang_forever(*args: object, **kwargs: object) -> MineruParseResponse:
        await asyncio.sleep(30)
        raise AssertionError("unreachable")

    @pytest.mark.asyncio
    async def test_multi_batch_conversion_times_out(self, slow_loader: MineruLoader):
        with patch.object(slow_loader, "_execute_conversion", AsyncMock(side_effect=self.hang_forever)):
            with pytest.raises(MineruNoAnswerError, match="timed out after"):
                await slow_loader.aload_data_from_bytes(make_pdf(4), FILENAME, embed_base64=True)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("content", "filename"),
        [(b"png-bytes", "scan.png"), (make_pdf(2), FILENAME)],
        ids=["image", "single-batch-pdf"],
    )
    async def test_unbatched_conversion_times_out_without_a_resend(
        self, slow_loader: MineruLoader, content: bytes, filename: str
    ):
        """The deadline starts before the upload, so it runs out ahead of the request's read timeout."""
        execute_conversion = AsyncMock(side_effect=self.hang_forever)
        with patch.object(slow_loader, "_execute_conversion", execute_conversion):
            with pytest.raises(MineruNoAnswerError, match="timed out after"):
                await slow_loader.aload_data_from_bytes(content, filename, embed_base64=True)

        assert execute_conversion.await_count == 1


class TestErrorClassification:
    VLM_UNREACHABLE = "Failed to connect to server http://litellm:4000. Please check if the server is running."
    CORRUPT_PDF = "Failed to load document (PDFium: Data format error)."
    ENCRYPTED_PDF = "Failed to load document (PDFium: Incorrect password error)."

    def make_http_response(self, status_code: int) -> httpx.Response:
        return httpx.Response(status_code=status_code, text="details")

    def make_failed_task_response(self, error: str) -> httpx.Response:
        """The body MinerU 3.4.5 answers a failed parse task with, trimmed to the fields that matter here."""
        return httpx.Response(409, json={"status": "failed", "error": error, "message": "Task execution failed"})

    def test_server_error_is_transient(self):
        with pytest.raises(MineruTransientError):
            MineruLoader._raise_for_status(self.make_http_response(500), FILENAME)

    def test_capacity_rejection_is_transient(self):
        with pytest.raises(MineruTransientError):
            MineruLoader._raise_for_status(self.make_http_response(503), FILENAME)

    def test_rate_limit_is_transient(self):
        with pytest.raises(MineruTransientError):
            MineruLoader._raise_for_status(self.make_http_response(429), FILENAME)

    def test_client_error_is_not_transient(self):
        with pytest.raises(MineruRequestError):
            MineruLoader._raise_for_status(self.make_http_response(400), FILENAME)

    def test_failed_parse_task_is_transient(self):
        failed_task_response = self.make_failed_task_response(self.VLM_UNREACHABLE)
        with pytest.raises(MineruTransientError):
            MineruLoader._raise_for_status(failed_task_response, FILENAME)

    @pytest.mark.parametrize("error", [CORRUPT_PDF, ENCRYPTED_PDF])
    def test_unreadable_pdf_is_not_transient(self, error: str):
        failed_task_response = self.make_failed_task_response(error)
        with pytest.raises(MineruRequestError):
            MineruLoader._raise_for_status(failed_task_response, FILENAME)

    @pytest.mark.asyncio
    async def test_failed_parse_task_is_sent_again(self, loader: MineruLoader):
        post = AsyncMock(return_value=self.make_failed_task_response(self.VLM_UNREACHABLE))
        pdf_bytes = make_pdf(1)
        with (
            patch.object(httpx.AsyncClient, "post", post),
            patch.object(loader, "_retry_kwargs", return_value=fast_retry_kwargs(loader)),
        ):
            with pytest.raises(MineruTransientError):
                await loader.aload_data_from_bytes(pdf_bytes, FILENAME, embed_base64=True)

        assert post.await_count == 4

    @pytest.mark.asyncio
    async def test_unreadable_pdf_is_sent_once(self, loader: MineruLoader):
        post = AsyncMock(return_value=self.make_failed_task_response(self.CORRUPT_PDF))
        pdf_bytes = make_pdf(1)
        with (
            patch.object(httpx.AsyncClient, "post", post),
            patch.object(loader, "_retry_kwargs", return_value=fast_retry_kwargs(loader)),
        ):
            with pytest.raises(MineruRequestError):
                await loader.aload_data_from_bytes(pdf_bytes, FILENAME, embed_base64=True)

        assert post.await_count == 1

    @pytest.mark.asyncio
    async def test_unanswered_request_is_not_sent_again(self, loader: MineruLoader):
        post = AsyncMock(side_effect=httpx.ReadTimeout("no answer"))
        pdf_bytes = make_pdf(1)
        with (
            patch.object(httpx.AsyncClient, "post", post),
            patch.object(loader, "_retry_kwargs", return_value=fast_retry_kwargs(loader)),
        ):
            with pytest.raises(MineruNoAnswerError):
                await loader.aload_data_from_bytes(pdf_bytes, FILENAME, embed_base64=True)

        assert post.await_count == 1

    @pytest.mark.asyncio
    async def test_unreachable_mineru_is_tried_again(self, loader: MineruLoader):
        post = AsyncMock(side_effect=httpx.ConnectError("connection refused"))
        pdf_bytes = make_pdf(1)
        with (
            patch.object(httpx.AsyncClient, "post", post),
            patch.object(loader, "_retry_kwargs", return_value=fast_retry_kwargs(loader)),
        ):
            with pytest.raises(MineruTransientError):
                await loader.aload_data_from_bytes(pdf_bytes, FILENAME, embed_base64=True)

        assert post.await_count == 4

    def test_success_passes(self):
        MineruLoader._raise_for_status(self.make_http_response(200), FILENAME)

    @pytest.mark.asyncio
    async def test_request_error_is_not_retried(self, loader: MineruLoader):
        mock = AsyncMock(side_effect=MineruRequestError("unsupported file type"))
        with patch.object(loader, "_execute_conversion", mock):
            with pytest.raises(MineruRequestError):
                await loader.aload_data_from_bytes(make_pdf(2), FILENAME, embed_base64=True)

        assert mock.await_count == 1

    def test_retry_gives_four_attempts_over_about_half_a_minute(self, loader: MineruLoader):
        retry_kwargs = loader._retry_kwargs()
        assert retry_kwargs["stop"].max_attempt_number == 4
        assert retry_kwargs["wait"].min == 5
        assert retry_kwargs["wait"].multiplier == 5


class TestParseRequest:
    @pytest.mark.asyncio
    async def test_mineru_picks_the_model_and_describes_no_images(self, loader: MineruLoader):
        answer = httpx.Response(200, json=make_response("content", 1).model_dump())
        post = AsyncMock(return_value=answer)
        with patch.object(httpx.AsyncClient, "post", post):
            await loader.aload_data_from_bytes(make_pdf(1), FILENAME, embed_base64=True)

        form = post.await_args.kwargs["data"]
        assert "model_name" not in form
        assert form["image_analysis"] == "false"
        assert form["backend"] == "vlm-http-client"


class TestSyncWrapper:
    def test_load_data_round_trips(self, loader: MineruLoader, tmp_path):
        pdf_path = tmp_path / FILENAME
        pdf_path.write_bytes(make_pdf(2))

        mock = AsyncMock(return_value=make_response("content", 2))
        with patch.object(loader, "_execute_conversion", mock):
            documents = loader.load_data(str(pdf_path))

        assert documents[0].text == f"content\n\n{PAGE_BREAK}"
        assert documents[0].metadata[NUMBER_OF_PAGES] == 2


class TestParseCache:
    @pytest.mark.asyncio
    async def test_second_parse_of_same_bytes_skips_mineru(self, loader: MineruLoader):
        mock = AsyncMock(return_value=make_response("content", 2))
        with patch.object(loader, "_execute_conversion", mock):
            first = await loader.aload_data_from_bytes(make_pdf(2), FILENAME, embed_base64=True)
            second = await MineruLoader().aload_data_from_bytes(make_pdf(2), FILENAME, embed_base64=True)

        assert mock.await_count == 1
        assert second[0].text == first[0].text
        assert second[0].metadata == first[0].metadata

    @pytest.mark.asyncio
    async def test_cache_ignores_filename_but_not_extension(self, loader: MineruLoader):
        mock = AsyncMock(
            side_effect=lambda content, filename, *args: make_response("content", 1, stem=filename.rsplit(".", 1)[0])
        )
        with patch.object(loader, "_execute_conversion", mock):
            await loader.aload_data_from_bytes(make_pdf(1), "first.pdf", embed_base64=True)
            await loader.aload_data_from_bytes(make_pdf(1), "renamed.pdf", embed_base64=True)
            await loader.aload_data_from_bytes(make_pdf(1), "first.png", embed_base64=True)

        assert mock.await_count == 2

    @pytest.mark.asyncio
    async def test_different_bytes_are_parsed_separately(self, loader: MineruLoader):
        mock = AsyncMock(side_effect=[make_response("one", 1), make_response("two", 2)])
        with patch.object(loader, "_execute_conversion", mock):
            first = await loader.aload_data_from_bytes(make_pdf(1), FILENAME, embed_base64=True)
            second = await loader.aload_data_from_bytes(make_pdf(2), FILENAME, embed_base64=True)

        assert (first[0].text, second[0].text) == ("one", f"two\n\n{PAGE_BREAK}")

    @pytest.mark.asyncio
    async def test_text_only_request_is_served_by_a_conversion_with_images(self, loader: MineruLoader):
        cached = MineruFileResult(backend="b", version="v", md_content="cached", num_pages=1, images={})
        await loader.parse_cache.put(b"bytes", FILENAME, True, cached)

        assert await loader.parse_cache.get(b"bytes", FILENAME, include_images=False) == cached

    @pytest.mark.asyncio
    async def test_request_with_images_is_not_served_by_a_text_only_conversion(self, loader: MineruLoader):
        cached = MineruFileResult(backend="b", version="v", md_content="cached", num_pages=1, images={})
        await loader.parse_cache.put(b"bytes", FILENAME, False, cached)

        assert await loader.parse_cache.get(b"bytes", FILENAME, include_images=True) is None

    def test_changing_output_settings_changes_the_key(self, monkeypatch: pytest.MonkeyPatch):
        before = MineruLoader().parse_cache.object_key(b"bytes", FILENAME, MineruParseCache.WITH_IMAGES)
        monkeypatch.setenv("MINERU_TABLE_ENABLE", "false")
        after = MineruLoader().parse_cache.object_key(b"bytes", FILENAME, MineruParseCache.WITH_IMAGES)

        assert before != after

    def test_ocr_model_changes_the_key(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("MINERU_VLM_NAME", "text-generation/MinerU2.5-2509-1.2B")
        cpu_stack_key = MineruLoader().parse_cache.object_key(b"bytes", FILENAME, MineruParseCache.WITH_IMAGES)
        monkeypatch.setenv("MINERU_VLM_NAME", "text-generation/MinerU2.5-Pro-2605-1.2B")
        gpu_stack_key = MineruLoader().parse_cache.object_key(b"bytes", FILENAME, MineruParseCache.WITH_IMAGES)

        assert cpu_stack_key != gpu_stack_key

    def test_service_urls_do_not_change_the_key(self, monkeypatch: pytest.MonkeyPatch):
        before = MineruLoader().parse_cache.object_key(b"bytes", FILENAME, MineruParseCache.WITH_IMAGES)
        monkeypatch.setenv("MINERU_API_BASE_URL", "http://elsewhere:8000")
        after = MineruLoader().parse_cache.object_key(b"bytes", FILENAME, MineruParseCache.WITH_IMAGES)

        assert before == after

    @pytest.mark.asyncio
    async def test_failed_conversion_is_not_cached(self, loader: MineruLoader, in_memory_parse_cache: dict[str, bytes]):
        pdf = make_pdf(1)
        with patch.object(loader, "_execute_conversion", AsyncMock(side_effect=MineruRequestError("rejected"))):
            with pytest.raises(MineruRequestError):
                await loader.aload_data_from_bytes(pdf, FILENAME, embed_base64=True)

        assert in_memory_parse_cache == {}

    @pytest.mark.asyncio
    async def test_the_span_carries_the_key_not_the_document(
        self, loader: MineruLoader, monkeypatch: pytest.MonkeyPatch
    ):
        span = MagicMock()
        tracer = MagicMock()
        tracer.start_as_current_span.return_value.__enter__.return_value = span
        monkeypatch.setattr(
            "swiss_ai_hub.core.generative_ai.document.loaders.mineru_parse_cache.get_tracer", lambda name: tracer
        )
        result = MineruFileResult(backend="b", version="v", md_content="secret text", num_pages=1, images={})
        await loader.parse_cache.put(b"bytes", FILENAME, True, result)

        await loader.parse_cache.get(b"bytes", FILENAME, True)

        recorded = str(tracer.start_as_current_span.call_args_list) + str(span.mock_calls)
        assert "secret text" not in recorded
        span.set_attributes.assert_called_once()


class TestConversionSlots:
    @staticmethod
    def tracking_conversion(in_flight: list[int]) -> AsyncMock:
        async def execute(
            file_bytes: bytes,
            filename: str,
            include_images: bool,
            start_page_id: int | None = None,
            end_page_id: int | None = None,
        ) -> MineruParseResponse:
            in_flight[0] += 1
            in_flight[1] = max(in_flight[1], in_flight[0])
            await asyncio.sleep(0.01)
            in_flight[0] -= 1
            return make_response("content", 1)

        return AsyncMock(side_effect=execute)

    @pytest.mark.asyncio
    async def test_loaders_sharing_slots_convert_no_more_documents_at_once_than_there_are_slots(self):
        slots = asyncio.Semaphore(2)
        in_flight = [0, 0]
        loaders = [MineruLoader(conversion_slots=slots) for _ in range(6)]

        with patch.object(MineruLoader, "_execute_conversion", self.tracking_conversion(in_flight)):
            await asyncio.gather(
                *(
                    loader.aload_data_from_bytes(f"document {index}".encode(), FILENAME, embed_base64=True)
                    for index, loader in enumerate(loaders)
                )
            )

        assert in_flight[1] == 2

    @pytest.mark.asyncio
    async def test_cached_document_does_not_wait_for_a_slot(self):
        slots = asyncio.Semaphore(1)
        with patch.object(MineruLoader, "_execute_conversion", AsyncMock(return_value=make_response("content", 1))):
            await MineruLoader(conversion_slots=slots).aload_data_from_bytes(b"bytes", FILENAME, embed_base64=True)

        async with slots:
            documents = await asyncio.wait_for(
                MineruLoader(conversion_slots=slots).aload_data_from_bytes(b"bytes", FILENAME, embed_base64=True),
                timeout=1,
            )

        assert documents[0].text == "content"

    @pytest.mark.asyncio
    async def test_failed_conversion_gives_its_slot_back(self):
        slots = asyncio.Semaphore(1)
        failing = AsyncMock(side_effect=MineruRequestError("rejected"))
        loader = MineruLoader(conversion_slots=slots)
        with patch.object(MineruLoader, "_execute_conversion", failing), pytest.raises(MineruRequestError):
            await loader.aload_data_from_bytes(b"bytes", FILENAME, embed_base64=True)

        assert not slots.locked()
