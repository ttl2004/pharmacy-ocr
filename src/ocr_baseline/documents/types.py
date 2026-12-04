"""Kết quả trích text của một tài liệu."""
from dataclasses import dataclass, field

METHOD_IMAGE_OCR = "image_ocr"
METHOD_PDF_TEXT = "pdf_text"
METHOD_PDF_OCR = "pdf_ocr"
METHOD_PDF_MIXED = "pdf_mixed"
METHOD_DOCX_TEXT = "docx_text"


@dataclass(frozen=True)
class DocumentText:
    text: str
    method: str
    pages: list[dict] = field(default_factory=list)  # [{"index", "method": "text"|"ocr"}], chỉ có với PDF
    engine: str | None = None  # engine OCR thực tế; None khi không phải OCR trang nào
