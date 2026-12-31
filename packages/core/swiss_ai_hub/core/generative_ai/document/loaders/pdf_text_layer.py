import logging
import re
from io import BytesIO
from typing import ClassVar, Self

from pydantic import BaseModel
from pypdf import PageObject, PdfReader

logger = logging.getLogger(__name__)


class PdfTextLayer(BaseModel):
    """The text a PDF itself holds, line by line as laid out on the page, with wide gaps between columns."""

    # Text drawn invisibly over a scan is another tool's OCR, no better a source than MinerU's own reading.
    INVISIBLE_TEXT: ClassVar[re.Pattern[bytes]] = re.compile(rb"(?<![\d.])3\s+Tr\b")

    lines: list[str]

    @classmethod
    def from_pdf(cls, file_bytes: bytes, filename: str) -> Self:
        """Empty for a scan, and for a PDF pypdf cannot read: MinerU may still have parsed it. Any error counts, since
        malformed files make pypdf raise far more than its own errors."""
        try:
            pages = list(PdfReader(BytesIO(file_bytes)).pages)
        except Exception as e:
            logger.warning(f"[PdfTextLayer] {filename} has no readable text layer: {type(e).__name__}: {e}")
            return cls(lines=[])
        return cls(
            lines=[line for number, page in enumerate(pages, start=1) for line in cls._lines(page, number, filename)]
        )

    @staticmethod
    def _lines(page: PageObject, number: int, filename: str) -> list[str]:
        """Any error skips the page: a document MinerU could parse must not fail over a check of its text."""
        try:
            contents = page.get_contents()
            if contents is None or PdfTextLayer.INVISIBLE_TEXT.search(contents.get_data()):
                return []
            text = page.extract_text(extraction_mode="layout")
        except Exception as e:
            logger.warning(f"[PdfTextLayer] Page {number} of {filename} skipped: {type(e).__name__}: {e}")
            return []
        return [line.strip() for line in text.splitlines() if line.strip()]
