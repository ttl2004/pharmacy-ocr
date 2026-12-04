"""Lấy text từ nguồn của một extraction: tài liệu (PDF/DOCX) hoặc các ảnh."""
from typing import Any, Callable

from ..documents import KIND_PDF, METHOD_IMAGE_OCR, DocumentText, extract_docx, extract_pdf
from ..images import ImageStore, decode_image, read_image
from ..pipeline import run_ocr
from ..runtime_config import RuntimeConfig
from ..storage import ExtractionRepository, ExtractionRow


class MissingSourceFile(Exception):
    """File nguồn không còn trong kho; message dùng làm lỗi của extraction."""


def extract_source_text(row: ExtractionRow, extractions: ExtractionRepository, store: ImageStore,
                        config: RuntimeConfig, get_engine: Callable[[str], Any]) -> DocumentText:
    def ocr(images):
        return run_ocr(images, config, get_engine)

    if row.document_kind:
        content = store.get(row.document_path)
        if content is None:
            raise MissingSourceFile("Thiếu file tài liệu")
        if row.document_kind == KIND_PDF:
            return extract_pdf(content, lambda image: ocr([image]))
        return extract_docx(content)

    contents = [read_image(store, rec) for rec in extractions.list_images(row.id)]
    if any(content is None for content in contents):
        raise MissingSourceFile("Thiếu file ảnh")
    outcome = ocr([decode_image(content) for content in contents])
    return DocumentText(text=outcome.raw, method=METHOD_IMAGE_OCR, engine=outcome.engine)
