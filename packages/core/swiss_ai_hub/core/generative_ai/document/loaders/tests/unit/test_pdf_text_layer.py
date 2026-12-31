from io import BytesIO
from unittest.mock import Mock

import pytest
from pypdf import PageObject, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from swiss_ai_hub.core.generative_ai.document.loaders.pdf_text_layer import PdfTextLayer


def pdf(*contents: str) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Courier"),
        }
    )
    for content in contents:
        page = writer.add_blank_page(width=595, height=842)
        stream = DecodedStreamObject()
        stream.set_data(content.encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
        )
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


ROW = "BT /F1 10 Tf 50 700 Td (15 Hosting) Tj ET BT /F1 10 Tf 400 700 Td (14.29) Tj ET"
SECOND = "BT /F1 10 Tf 50 700 Td (Second page) Tj ET"


def test_columns_are_separated_by_a_wide_gap() -> None:
    ((line,),) = PdfTextLayer.from_pdf(pdf(ROW), "invoice.pdf").pages

    assert line.split("  ")[0] == "15 Hosting"
    assert line.split("  ")[-1].strip() == "14.29"


def test_invisible_text_over_a_scan_is_left_out() -> None:
    assert PdfTextLayer.from_pdf(pdf(f"3 Tr {ROW}", SECOND), "scan.pdf").pages == [[], ["Second page"]]


def test_a_page_without_text_and_a_broken_file_hold_no_lines() -> None:
    assert PdfTextLayer.from_pdf(pdf(""), "blank.pdf").pages == [[]]
    assert PdfTextLayer.from_pdf(b"not a pdf", "broken.pdf").pages == []


@pytest.mark.parametrize("error", [KeyError("/Root"), ValueError("bad xref"), RecursionError()])
def test_a_file_pypdf_fails_on_in_any_way_holds_no_lines(error: Exception, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(f"{PdfTextLayer.__module__}.PdfReader", Mock(side_effect=error))

    assert PdfTextLayer.from_pdf(pdf(ROW), "malformed.pdf").pages == []


def test_a_page_pypdf_fails_on_does_not_lose_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    extract = PageObject.extract_text

    def failing(page: PageObject, *args: object, **kwargs: object) -> str:
        text = extract(page, *args, **kwargs)
        if "Hosting" in text:
            raise KeyError("/Widths")
        return text

    monkeypatch.setattr(PageObject, "extract_text", failing)

    assert PdfTextLayer.from_pdf(pdf(ROW, SECOND), "invoice.pdf").pages == [[], ["Second page"]]
