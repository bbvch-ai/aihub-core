import base64
import io
import zipfile

from openpyxl.drawing.image import Image
from openpyxl.drawing.spreadsheet_drawing import SpreadsheetDrawing
from openpyxl.packaging.relationship import get_dependents, get_rels_path
from openpyxl.reader.drawings import find_images
from openpyxl.reader.excel import ExcelReader


class XlsxSheetImages:
    """The pictures placed on each sheet of an xlsx workbook, as markdown images with data URIs.

    The read-only reader `XlsxMarkdownConverter` streams cells with never loads drawings, so a workbook whose content
    is a pasted picture, a scanned form or an infographic was read as empty sheets. Only the drawing parts are read
    here, never the cells, which keeps a large sheet as cheap as before. The data URIs are what `MarkItDownLoader`
    already turns into stored figures for Word and PowerPoint pictures.
    """

    @staticmethod
    def by_sheet(file_bytes: bytes) -> dict[str, list[str]]:
        """Each worksheet's pictures in reading order, top to bottom and left to right, by the sheet's name."""
        reader = ExcelReader(io.BytesIO(file_bytes), read_only=True)
        try:
            reader.read_manifest()
            reader.read_workbook()
            return {
                sheet.name: XlsxSheetImages._markdown_images(reader.archive, relation.target)
                for sheet, relation in reader.parser.find_sheets()
            }
        finally:
            reader.archive.close()

    @staticmethod
    def _markdown_images(archive: zipfile.ZipFile, sheet_path: str) -> list[str]:
        rels_path = get_rels_path(sheet_path)
        if rels_path not in archive.namelist():
            return []
        drawings = get_dependents(archive, rels_path).find(SpreadsheetDrawing._rel_type)
        images = [image for drawing in drawings for image in find_images(archive, drawing.target)[1]]
        return [
            f"![](data:image/{image.format};base64,{base64.b64encode(image._data()).decode()})"
            for image in sorted(images, key=XlsxSheetImages._position)
        ]

    @staticmethod
    def _position(image: Image) -> tuple[int, int]:
        """An absolute anchor carries no cell, so such a picture is placed first."""
        cell = getattr(image.anchor, "_from", None)
        return (cell.row, cell.col) if cell else (0, 0)
