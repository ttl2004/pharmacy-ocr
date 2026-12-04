"""Nhận dạng tài liệu tải lên theo nội dung, không tin đuôi file."""
import io
import zipfile

KIND_PDF = "pdf"
KIND_DOCX = "docx"

DOCUMENT_CONTENT_TYPES = {
    KIND_PDF: "application/pdf",
    KIND_DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

# Chặn zip bom: tổng dung lượng sau giải nén của một DOCX
_MAX_DOCX_UNCOMPRESSED = 200 * 1024 * 1024


def detect_document(data: bytes) -> str | None:
    """Trả "pdf", "docx" hoặc None. DOCX phải là zip chứa `word/document.xml`."""
    if data[:5] == b"%PDF-":
        return KIND_PDF
    if data[:4] != b"PK\x03\x04":
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError):
        return None
    if sum(i.file_size for i in infos) > _MAX_DOCX_UNCOMPRESSED:
        return None
    return KIND_DOCX if any(i.filename == "word/document.xml" for i in infos) else None
