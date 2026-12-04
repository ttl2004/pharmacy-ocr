"""Trích text từ DOCX: đoạn văn và bảng theo đúng thứ tự trong thân tài liệu.

Không đọc header/footer và không OCR ảnh nhúng.
"""
import io

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from ..images.validation import UploadRejected
from .types import METHOD_DOCX_TEXT, DocumentText


def _table_lines(table: Table) -> list[str]:
    lines = []
    for row in table.rows:
        cells, seen = [], []
        for cell in row.cells:
            # Ô gộp xuất hiện lặp lại trong row.cells: chỉ lấy một lần
            if cell._tc in seen:
                continue
            seen.append(cell._tc)
            cells.append(cell.text.strip())
        lines.append("\t".join(cells))
    return lines


def extract_docx(data: bytes) -> DocumentText:
    try:
        doc = Document(io.BytesIO(data))
        lines: list[str] = []
        for block in doc.element.body.iterchildren():
            if block.tag.endswith("}p"):
                lines.append(Paragraph(block, doc).text)
            elif block.tag.endswith("}tbl"):
                lines.extend(_table_lines(Table(block, doc)))
    except Exception as e:
        raise UploadRejected("unsupported_format", f"Không đọc được DOCX: {type(e).__name__}") from e
    return DocumentText(text="\n".join(lines).strip(), method=METHOD_DOCX_TEXT)
