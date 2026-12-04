"""Trích text từ tài liệu HDSD (PDF, DOCX)."""
from .detect import DOCUMENT_CONTENT_TYPES, KIND_DOCX, KIND_PDF, detect_document
from .docx_text import extract_docx
from .pdf_text import count_pdf_pages, extract_pdf
from .types import METHOD_IMAGE_OCR, DocumentText

__all__ = [
    "DOCUMENT_CONTENT_TYPES", "KIND_DOCX", "KIND_PDF", "detect_document",
    "extract_docx", "count_pdf_pages", "extract_pdf", "METHOD_IMAGE_OCR", "DocumentText",
]
