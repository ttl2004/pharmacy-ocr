"""Trích text từ PDF: trang có lớp text thì đọc thẳng, trang scan thì render rồi OCR.

PDFium không an toàn khi nhiều thread gọi cùng lúc (worker và request upload), nên mọi lời gọi PDFium nằm trong
`_LOCK`; lời gọi OCR (chậm) nằm ngoài khoá.
"""
import threading
from contextlib import contextmanager
from typing import Any, Callable

import numpy as np
import pypdfium2 as pdfium

from ..images.validation import UploadRejected
from .types import METHOD_PDF_MIXED, METHOD_PDF_OCR, METHOD_PDF_TEXT, DocumentText

_LOCK = threading.Lock()
# Trang có ít ký tự hơn mức này (không tính khoảng trắng) coi như trang scan
_MIN_TEXT_CHARS = 50
_RENDER_DPI = 200
_MAX_RENDER_SIDE = 3500
_PAGE_TEXT, _PAGE_OCR = "text", "ocr"


@contextmanager
def _open(data: bytes):
    with _LOCK:
        try:
            doc = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as e:
            raise UploadRejected("unsupported_format", "Không đọc được PDF (file hỏng hoặc có mật khẩu)") from e
    try:
        yield doc
    finally:
        with _LOCK:
            doc.close()


def count_pdf_pages(data: bytes) -> int:
    with _open(data) as doc:
        with _LOCK:
            return len(doc)


def _read_page(doc, index: int) -> tuple[str | None, np.ndarray | None]:
    """Trả (text, None) nếu trang có lớp text, ngược lại (None, ảnh BGR của trang)."""
    with _LOCK:
        page = doc[index]
        try:
            text_page = page.get_textpage()
            try:
                # Một số PDF có ký tự NUL trong lớp text; PostgreSQL của backend từ chối ký tự này
                text = text_page.get_text_range().replace("\x00", "")
            finally:
                text_page.close()
            if len("".join(text.split())) >= _MIN_TEXT_CHARS:
                return text, None
            width, height = page.get_size()
            scale = min(_RENDER_DPI / 72, _MAX_RENDER_SIDE / max(width, height, 1))
            bitmap = page.render(scale=scale)
            try:
                # Mặc định PDFium render theo thứ tự BGR, đúng định dạng engine OCR cần
                return None, bitmap.to_numpy()[:, :, :3].copy()
            finally:
                bitmap.close()
        finally:
            page.close()


def extract_pdf(data: bytes, ocr_page: Callable[[np.ndarray], Any]) -> DocumentText:
    """`ocr_page` trả OcrOutcome (engine, raw). Lỗi ở bất kỳ trang nào làm cả tài liệu lỗi, không trả text thiếu."""
    texts: list[str] = []
    pages: list[dict] = []
    engine: str | None = None
    with _open(data) as doc:
        with _LOCK:
            count = len(doc)
        for index in range(count):
            text, image = _read_page(doc, index)
            method = _PAGE_TEXT
            if image is not None:
                outcome = ocr_page(image)
                text, engine, method = outcome.raw, outcome.engine, _PAGE_OCR
            pages.append({"index": index, "method": method})
            if text and text.strip():
                texts.append(text.strip())
    used = {p["method"] for p in pages}
    method = METHOD_PDF_MIXED if len(used) > 1 else METHOD_PDF_OCR if _PAGE_OCR in used else METHOD_PDF_TEXT
    return DocumentText(text="\n\n".join(texts), method=method, pages=pages, engine=engine)
