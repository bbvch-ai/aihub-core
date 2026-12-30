import asyncio
import json
import logging
import math
import os
from collections.abc import Awaitable
from contextlib import nullcontext
from io import BytesIO
from typing import TYPE_CHECKING, Annotated, Any

import httpx
from llama_index.core.readers.base import BaseReader
from llama_index.core.readers.file.base import get_default_fs
from llama_index.core.schema import Document
from pydantic import BaseModel
from pypdf import PdfReader
from pypdf.errors import PyPdfError
from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from swiss_ai_hub.core.generative_ai.document.loaders.document_intelligence_loader import PAGE_BREAK
from swiss_ai_hub.core.generative_ai.document.loaders.mineru_file_result import MineruFileResult
from swiss_ai_hub.core.generative_ai.document.loaders.mineru_inline_latex import MineruInlineLatex
from swiss_ai_hub.core.generative_ai.document.loaders.mineru_page_breaks import MineruPageBreaks
from swiss_ai_hub.core.generative_ai.document.loaders.mineru_page_margins import MineruPageMargins
from swiss_ai_hub.core.generative_ai.document.loaders.mineru_parse_cache import MineruParseCache
from swiss_ai_hub.core.generative_ai.document.loaders.mineru_text_layer_repair import MineruTextLayerRepair
from swiss_ai_hub.core.generative_ai.document.loaders.pdf_text_layer import PdfTextLayer
from swiss_ai_hub.core.generative_ai.document.tables.html_table_converter import HtmlTableConverter
from swiss_ai_hub.core.generative_ai.document.tables.markdown_table import wrap_markdown_tables
from swiss_ai_hub.core.generative_ai.utils.image_processor import embed_images_as_base64, extract_and_upload_images
from swiss_ai_hub.core.infrastructure.api.ai_hub_settings import AIHubSettings
from swiss_ai_hub.core.infrastructure.mineru.mineru_settings import MineruSettings
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
from swiss_ai_hub.core.persistence.rag.vectors.node_metadata import (
    NUMBER_OF_PAGES,
)

if TYPE_CHECKING:
    from fsspec import AbstractFileSystem

logger = logging.getLogger(__name__)


class MineruTransientError(Exception):
    """Raised when MinerU API returns an error that can be retried."""


class MineruRequestError(Exception):
    """Raised when MinerU rejects a request for a reason retrying cannot fix."""


class MineruNoAnswerError(Exception):
    """Raised when MinerU took a request but did not answer in time; it keeps parsing, so a resend would parse twice."""


class MineruParseResponse(BaseModel):
    """Response schema from MinerU /file_parse endpoint."""

    backend: str
    version: str
    results: dict[str, dict[str, Any]]


class MineruLoader(BaseReader):
    """
    Document loader using MinerU's HTTP API.

    Communicates with MinerU exclusively via HTTP, keeping MinerU and its
    dependencies out of the platform's packages. Supports PDF and image files
    with OCR, table detection, and formula extraction.
    """

    CONTENT_TYPE_MAP: dict[str, str] = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
        ".webp": "image/webp",
        ".tiff": "image/tiff",
        ".jp2": "image/jp2",
    }
    UNREADABLE_PDF_ERROR: str = "Failed to load document (PDFium:"
    NOT_SENT_AGAIN: str = (
        "Not sent again: MinerU keeps parsing a request after its caller gives up, so each resend would queue another "
        "copy."
    )

    def __init__(
        self,
        *args: Any,
        config: Annotated[MineruSettings | None, "The deployment's settings when not given"] = None,
        conversion_slots: Annotated[
            asyncio.Semaphore | None,
            "Shared by a caller's loaders to bound its conversions at once; a cached document never waits for one",
        ] = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.config = config or MineruSettings()
        self.parse_cache = MineruParseCache(self.config)
        self.conversion_slots = conversion_slots

    @trace_fn
    def load_data(
        self,
        file: str,
        extra_info: dict | None = None,
        fs: "AbstractFileSystem | None" = None,
        include_images: bool = True,
    ) -> list[Document]:
        """Load and process document synchronously using MinerU API.

        Not supported in async contexts — use aload_data() instead.
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise RuntimeError(
                "MineruLoader.load_data() cannot be called from within an existing async event loop. "
                "Use aload_data() instead."
            )
        return asyncio.run(self.aload_data(file, extra_info, fs, include_images))

    async def aload_data(
        self,
        file: str,
        extra_info: dict | None = None,
        fs: "AbstractFileSystem | None" = None,
        include_images: bool = True,
    ) -> list[Document]:
        """Load and process document asynchronously using MinerU API."""
        fs = fs or get_default_fs()
        filename = os.path.basename(file)

        logger.debug(f"[MineruLoader] Starting async load for file: {filename}")

        file_bytes = await asyncio.to_thread(fs.cat_file, file)
        logger.debug(f"[MineruLoader] File read complete: {filename}, size: {len(file_bytes)} bytes")

        result = await self._convert_document(file_bytes, filename, include_images)
        logger.debug(f"[MineruLoader] Conversion complete for: {filename}")

        documents = await self._process_response(
            result=result,
            file=file,
            filename=filename,
            fs=fs,
            extra_info=extra_info,
            include_images=include_images,
        )

        logger.debug(f"[MineruLoader] Processing complete for: {filename}, returning {len(documents)} document(s)")
        return documents

    async def aload_data_from_bytes(
        self,
        content: bytes,
        filename: str,
        extra_info: dict | None = None,
        fs: "AbstractFileSystem | None" = None,
        include_images: bool = True,
        embed_base64: bool = False,
    ) -> list[Document]:
        """
        Load and process document from raw bytes.

        Used by the API layer when documents are uploaded directly rather than
        read from a filesystem.
        """
        if include_images and not embed_base64 and fs is None:
            raise ValueError(
                "Filesystem (fs) is required when include_images=True and embed_base64=False. "
                "Provide an S3 filesystem to store extracted images, or set embed_base64=True."
            )

        if fs is None:
            fs = get_default_fs()

        logger.debug(
            f"[MineruLoader] Processing from bytes: {filename}, {len(content)} bytes, embed_base64={embed_base64}"
        )

        result = await self._convert_document(content, filename, include_images=True)

        bucket_name = AIHubSettings().SHARED_BUCKET_NAME
        synthetic_file = f"{bucket_name}/api_uploads/{filename}"

        documents = await self._process_response(
            result=result,
            file=synthetic_file,
            filename=filename,
            fs=fs,
            extra_info=extra_info,
            include_images=include_images,
            embed_base64=embed_base64,
        )

        return documents

    async def _convert_document(
        self,
        file_bytes: bytes,
        filename: str,
        include_images: bool,
    ) -> MineruFileResult:
        """
        The single place every caller converts through, so the cache sits here: below the per-caller choice of
        how images come back (dropped, embedded, uploaded), which makes one entry serve all of them.
        """
        cached = await self.parse_cache.get(file_bytes, filename, include_images)
        if cached is not None:
            logger.info(f"[MineruLoader] {filename}: served from the parse cache")
            return cached
        async with self.conversion_slots or nullcontext():
            result = await self._convert_uncached(file_bytes, filename, include_images)
        result = await self._repaired_from_text_layer(result, file_bytes, filename)
        await self.parse_cache.put(file_bytes, filename, include_images, result)
        return result

    @staticmethod
    async def _repaired_from_text_layer(result: MineruFileResult, file_bytes: bytes, filename: str) -> MineruFileResult:
        if os.path.splitext(filename)[1].lower() != ".pdf":
            return result

        def repaired() -> str:
            return MineruTextLayerRepair.repair(result.md_content, PdfTextLayer.from_pdf(file_bytes, filename))

        return result.model_copy(update={"md_content": await asyncio.to_thread(repaired)})

    async def _convert_uncached(
        self,
        file_bytes: bytes,
        filename: str,
        include_images: bool,
    ) -> MineruFileResult:
        """
        Convert a document via MinerU, splitting large PDFs into page batches.

        MinerU renders all requested pages into memory at once, so parsing a
        whole large PDF in one request OOMs the server regardless of file size.
        Page-range requests keep server memory constant per batch.
        """
        ext = os.path.splitext(filename)[1].lower()
        batch_size = self.config.PAGE_BATCH_SIZE
        if ext != ".pdf" or batch_size <= 0:
            return await self._convert_unbatched(file_bytes, filename, include_images)

        try:
            total_pages = await asyncio.to_thread(self._count_pdf_pages, file_bytes)
        except PyPdfError as e:
            logger.warning(f"[MineruLoader] Page-count probe failed for {filename}, parsing unbatched: {e}")
            return await self._convert_unbatched(file_bytes, filename, include_images)

        ranges = self._page_ranges(total_pages, batch_size)
        if len(ranges) <= 1:
            return await self._convert_unbatched(file_bytes, filename, include_images)
        return await self._convert_batched(file_bytes, filename, include_images, ranges, total_pages)

    async def _convert_unbatched(self, file_bytes: bytes, filename: str, include_images: bool) -> MineruFileResult:
        return await self._with_deadline(
            self._convert_batch(file_bytes, filename, include_images, None, None),
            num_batches=1,
            filename=filename,
        )

    async def _convert_batched(
        self,
        file_bytes: bytes,
        filename: str,
        include_images: bool,
        ranges: list[tuple[int, int]],
        total_pages: int,
    ) -> MineruFileResult:
        semaphore = asyncio.Semaphore(self.config.MAX_CONCURRENT_BATCH_REQUESTS)

        async def convert_range(start: int, end: int) -> MineruFileResult:
            async with semaphore:
                logger.info(f"[MineruLoader] {filename}: parsing pages {start + 1}-{end + 1} of {total_pages}")
                return await self._convert_batch(file_bytes, filename, include_images, start, end)

        async def convert_all() -> MineruFileResult:
            tasks = []
            try:
                async with asyncio.TaskGroup() as task_group:
                    for start, end in ranges:
                        tasks.append(task_group.create_task(convert_range(start, end)))
            except ExceptionGroup as exception_group:
                raise self._unwrap_batch_failure(exception_group, filename)
            return self._merge_results([task.result() for task in tasks])

        return await self._with_deadline(convert_all(), num_batches=len(ranges), filename=filename)

    async def _with_deadline[T](self, awaitable: Awaitable[T], num_batches: int, filename: str) -> T:
        """
        Poison-document guard: the deadline scales with batch waves so a hung backend cannot stall a run forever.

        It starts before the upload, so for a single batch it runs out just ahead of the request's own read timeout and
        must fail the same way: MinerU is still parsing what was sent.
        """
        deadline = self.config.API_TIMEOUT * math.ceil(num_batches / self.config.MAX_CONCURRENT_BATCH_REQUESTS)
        try:
            return await asyncio.wait_for(awaitable, timeout=deadline)
        except TimeoutError as e:
            raise MineruNoAnswerError(
                f"MinerU conversion timed out after {deadline}s for {filename} ({num_batches} batches). "
                f"{self.NOT_SENT_AGAIN}"
            ) from e

    @staticmethod
    def _unwrap_batch_failure(exception_group: ExceptionGroup, filename: str) -> Exception:
        """
        Surface the batch failure itself instead of the TaskGroup wrapper.

        Consumers such as Dagster render only the linear __cause__/__context__ chain, so an
        ExceptionGroup reaches the UI as "1 sub-exception" with the actual error discarded.
        """
        leaves: list[Exception] = []
        pending: list[Exception] = list(exception_group.exceptions)
        while pending:
            exception = pending.pop(0)
            if isinstance(exception, ExceptionGroup):
                pending[:0] = exception.exceptions
            else:
                leaves.append(exception)

        if len(leaves) > 1:
            logger.error(
                f"[MineruLoader] {len(leaves)} page batches failed for {filename}, "
                f"reporting the first: {[repr(leaf) for leaf in leaves]}"
            )
        return leaves[0]

    @staticmethod
    def _count_pdf_pages(file_bytes: bytes) -> int:
        return len(PdfReader(BytesIO(file_bytes)).pages)

    @staticmethod
    def _page_ranges(total_pages: int, batch_size: int) -> list[tuple[int, int]]:
        return [(start, min(start + batch_size, total_pages) - 1) for start in range(0, total_pages, batch_size)]

    async def _convert_batch(
        self,
        file_bytes: bytes,
        filename: str,
        include_images: bool,
        start_page_id: int | None,
        end_page_id: int | None,
    ) -> MineruFileResult:
        """Call MinerU API for one page range (or the whole document), with retries."""
        async for attempt in AsyncRetrying(**self._retry_kwargs()):
            with attempt:
                response = await self._execute_conversion(
                    file_bytes, filename, include_images, start_page_id, end_page_id
                )
                return self._extract_file_result(response, filename)
        raise RuntimeError("Retry loop exited unexpectedly")

    async def _execute_conversion(
        self,
        file_bytes: bytes,
        filename: str,
        include_images: bool,
        start_page_id: int | None = None,
        end_page_id: int | None = None,
    ) -> MineruParseResponse:
        """Execute the conversion request to MinerU API."""
        ext = os.path.splitext(filename)[1].lower()
        content_type = self.CONTENT_TYPE_MAP.get(ext, "application/octet-stream")

        vlm_server_url = self.config.VLM_SERVER_URL.rstrip("/")
        vlm_headers = {}
        if self.config.VLM_SERVER_API_KEY.get_secret_value():
            vlm_headers["Authorization"] = f"Bearer {self.config.VLM_SERVER_API_KEY.get_secret_value()}"

        data = {
            "backend": "vlm-http-client",
            "server_url": f"{vlm_server_url}/v1/chat/completions",
            "return_md": "true",
            "return_middle_json": "true",
            "return_content_list": "true",
            "return_images": str(include_images).lower(),
            "formula_enable": str(self.config.FORMULA_ENABLE).lower(),
            "table_enable": str(self.config.TABLE_ENABLE).lower(),
            # MinerU 3.x describes images and charts by default, which only its Pro models were trained for; CPU stacks
            # parse with the 2509 model.
            "image_analysis": "false",
        }
        if start_page_id is not None:
            data["start_page_id"] = str(start_page_id)
        if end_page_id is not None:
            data["end_page_id"] = str(end_page_id)

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(self.config.API_TIMEOUT)) as client:
                logger.debug(f"[MineruLoader] Calling MinerU API for: {filename}")

                response = await client.post(
                    f"{self.config.API_BASE_URL}/file_parse",
                    files={"files": (filename, file_bytes, content_type)},
                    data=data,
                    headers=vlm_headers if vlm_headers else None,
                )

                self._raise_for_status(response, filename)
                return MineruParseResponse.model_validate(response.json())

        except httpx.ReadTimeout as e:
            logger.error(f"[MineruLoader] No answer for {filename} within {self.config.API_TIMEOUT}s")
            raise MineruNoAnswerError(
                f"MinerU did not answer within {self.config.API_TIMEOUT}s for {filename}. {self.NOT_SENT_AGAIN}"
            ) from e
        except httpx.HTTPError as e:
            logger.exception(f"[MineruLoader] HTTP error for {filename}: {type(e).__name__}: {e}")
            raise MineruTransientError(f"HTTP error: {type(e).__name__}: {e}") from e
        except OSError as e:
            logger.exception(f"[MineruLoader] Network error for {filename}: {type(e).__name__}: {e}")
            raise MineruTransientError(f"Network error: {type(e).__name__}: {e}") from e

    @staticmethod
    def _raise_for_status(response: httpx.Response, filename: str) -> None:
        """
        Server-side failures are worth retrying, other 4xx rejections are deterministic.

        409 is MinerU 3.x's answer for any parse task that failed, and its body carries only the exception text. Most
        causes pass, such as a VLM call LiteLLM could not serve, but a PDF that PDFium cannot open (corrupt or
        encrypted) fails the same way every time.
        """
        if response.status_code == 200:
            return
        logger.error(
            f"[MineruLoader] API request failed for {filename}: status={response.status_code}, response={response.text}"
        )
        if response.status_code == 409 and MineruLoader.UNREADABLE_PDF_ERROR in response.text:
            raise MineruRequestError(f"MinerU could not open {filename}: {response.text}")
        if response.status_code >= 500 or response.status_code in (409, 429):
            raise MineruTransientError(f"MinerU API request failed with status {response.status_code}: {response.text}")
        raise MineruRequestError(f"MinerU API rejected the request with status {response.status_code}: {response.text}")

    @staticmethod
    def _extract_file_result(response: MineruParseResponse, filename: str) -> MineruFileResult:
        file_stem = os.path.splitext(filename)[0]

        file_result = response.results.get(file_stem, {})
        if not file_result:
            logger.warning(f"[MineruLoader] No result for stem '{file_stem}', falling back to filename '{filename}'")
            file_result = response.results.get(filename, {})

        if not file_result:
            logger.exception(
                f"[MineruLoader] No result found for {filename}. Available keys: {response.results.keys()}"
            )
            raise ValueError(f"No result found for {filename} in MinerU response")

        md_content = file_result.get("md_content", "")
        if not md_content:
            logger.warning(f"[MineruLoader] Empty markdown content for {filename}")

        middle_json_str = file_result.get("middle_json", "{}")
        middle_json = json.loads(middle_json_str) if middle_json_str else {}
        num_pages = len(middle_json.get("pdf_info", []))
        content_list = file_result.get("content_list") or []
        if isinstance(content_list, str):
            content_list = json.loads(content_list)

        return MineruFileResult(
            backend=response.backend,
            version=response.version,
            md_content=MineruPageMargins.restore(
                MineruPageBreaks.insert(md_content or "", content_list, num_pages), content_list
            ),
            num_pages=num_pages,
            images=file_result.get("images", {}),
        )

    @staticmethod
    def _merge_results(results: list[MineruFileResult]) -> MineruFileResult:
        """Stitch page-batch results back together; batches arrive in page order.

        Each batch carries the breaks between its own pages, so one more goes between batches, also after a batch
        with no text, whose pages still count."""
        parts: list[str] = []
        for position, result in enumerate(results):
            if position:
                parts.append(PAGE_BREAK)
            if result.md_content:
                parts.append(result.md_content)
        return MineruFileResult(
            backend=results[0].backend,
            version=results[0].version,
            md_content="\n\n".join(parts),
            num_pages=sum(result.num_pages for result in results),
            images={name: data for result in results for name, data in result.images.items()},
        )

    async def _process_response(
        self,
        result: MineruFileResult,
        file: str,
        filename: str,
        fs: "AbstractFileSystem",
        extra_info: dict | None,
        include_images: bool,
        embed_base64: bool = False,
    ) -> list[Document]:
        """Process the merged MinerU result into Document objects."""
        md_content = result.md_content
        images = result.images

        if include_images and images:
            if embed_base64:
                md_content = embed_images_as_base64(
                    markdown_content=md_content,
                    images=images,
                    source_file=file,
                )
            else:
                md_content = await extract_and_upload_images(
                    markdown_content=md_content,
                    images=images,
                    fs=fs,
                    source_file=file,
                )

        # Order matters: wrap_markdown_tables looks for bare pipe tables, and the converter emits exactly that.
        # Converting first would leave every table wrapped twice as <table><table>...</table></table>.
        md_content = wrap_markdown_tables(md_content)
        md_content = HtmlTableConverter.convert(md_content)
        md_content = MineruInlineLatex.as_text(md_content)

        metadata = {
            NUMBER_OF_PAGES: result.num_pages,
            "backend": result.backend,
            "mineru_version": result.version,
        }

        if extra_info:
            metadata.update(extra_info)

        logger.debug(f"[MineruLoader] Processed {filename}: {result.num_pages} pages, {len(images)} images")

        return [Document(text=md_content, extra_info=metadata)]

    def _retry_kwargs(self) -> dict[str, Any]:
        """Return retry configuration for tenacity."""

        def log_retry(retry_state: RetryCallState) -> None:
            logger.warning(
                f"MinerU conversion failed (attempt {retry_state.attempt_number}), "
                f"retrying in {retry_state.next_action.sleep}s: {retry_state.outcome.exception()}"
            )

        return {
            "stop": stop_after_attempt(4),  # 3 retries + 1 initial attempt
            # 5s/10s/20s backoff (~35s window) rides out what passes: a VLM call LiteLLM could not serve (409), a
            # mineru-api restart (connection errors), and its task manager starting up (503). MinerU 3.x queues
            # requests instead of rejecting them when busy.
            "wait": wait_exponential(multiplier=5, min=5, max=64),
            "retry": retry_if_exception_type(MineruTransientError),
            "before_sleep": log_retry,
            "reraise": True,
        }
