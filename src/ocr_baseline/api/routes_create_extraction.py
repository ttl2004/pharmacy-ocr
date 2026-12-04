"""Endpoint tạo extraction: từ ảnh, từ tài liệu PDF/DOCX, hoặc trích field từ text đã duyệt."""
from uuid import uuid4

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse

from ..constants import MODE_FULL, MODE_LLM_ONLY, STATUS_QUEUED
from ..documents import DOCUMENT_CONTENT_TYPES, KIND_PDF, count_pdf_pages, detect_document
from ..images import UploadRejected, check_count, check_image, delete_images, optimize_to_webp, save_images
from .dependencies import resolve_prompt
from .errors import api_error
from .schemas import FieldsBody

router = APIRouter()


def _read_limited(upload: UploadFile, max_bytes: int) -> bytes:
    """Đọc tối đa max+1 byte là đủ để phát hiện file quá lớn."""
    limit = max_bytes + 1
    if upload.size is not None:
        limit = min(limit, upload.size)
    return upload.file.read(limit)


def _accepted(extraction_id: str) -> JSONResponse:
    return JSONResponse(status_code=202, content={"id": extraction_id, "status": STATUS_QUEUED})


def _create_from_images(state, config, images: list[UploadFile], prompt_id: int | None,
                        text_only: bool) -> JSONResponse:
    try:
        check_count(len(images), config.max_images)
        raw: list[bytes] = []
        for i, upload in enumerate(images):
            data = _read_limited(upload, config.max_image_bytes)
            check_image(data, i, config.max_image_bytes)
            raw.append(data)
        prompt = resolve_prompt(state, prompt_id)
        optimized = [optimize_to_webp(d, config.image_max_side, config.image_quality) for d in raw]
    except UploadRejected as e:
        raise api_error(e.code, e.message) from e

    extraction_id = uuid4().hex
    try:
        # save_images nằm trong try để lỗi ghi giữa chừng không để lại file mồ côi.
        records = save_images(state.images, extraction_id, optimized)
        state.extractions.create(extraction_id, prompt.id, MODE_FULL, records, text_only=text_only)
    except Exception:
        delete_images(state.images, extraction_id)
        raise
    return _accepted(extraction_id)


def _create_from_document(state, config, document: UploadFile, prompt_id: int | None,
                          text_only: bool) -> JSONResponse:
    data = _read_limited(document, config.max_document_bytes)
    if len(data) > config.max_document_bytes:
        raise api_error("document_too_large", f"Tài liệu vượt quá {config.max_document_mb} MB")
    kind = detect_document(data)
    if kind is None:
        raise api_error("unsupported_format", "Chỉ nhận tài liệu PDF hoặc DOCX")
    if kind == KIND_PDF:
        try:
            pages = count_pdf_pages(data)
        except UploadRejected as e:
            raise api_error(e.code, e.message) from e
        if pages > config.max_pdf_pages:
            raise api_error("too_many_pages", f"PDF tối đa {config.max_pdf_pages} trang, nhận được {pages}")

    prompt = resolve_prompt(state, prompt_id)
    extraction_id = uuid4().hex
    key = f"{extraction_id}/document.{kind}"
    try:
        state.images.put(key, data, DOCUMENT_CONTENT_TYPES[kind])
        state.extractions.create(extraction_id, prompt.id, MODE_FULL, [], text_only=text_only,
                                 document_kind=kind, document_path=key)
    except Exception:
        delete_images(state.images, extraction_id)
        raise
    return _accepted(extraction_id)


@router.post("/extractions")
def create_extraction(request: Request,
                      images: list[UploadFile] | None = File(None, alias="images[]"),
                      document: UploadFile | None = File(None),
                      prompt_id: int | None = Form(None),
                      text_only: bool = Form(False)):
    """Nhận ảnh (tối ưu thành WebP) hoặc một tài liệu PDF/DOCX, lưu và xếp job vào hàng đợi (202)."""
    state = request.app.state
    config = request.state.upload_config
    if document is not None:
        if images:
            raise api_error("invalid_request", "Chỉ gửi ảnh hoặc một tài liệu, không gửi cả hai")
        return _create_from_document(state, config, document, prompt_id, text_only)
    return _create_from_images(state, config, images or [], prompt_id, text_only)


@router.post("/extractions/fields")
def create_field_extraction(body: FieldsBody, request: Request):
    """Xếp job trích field từ text đã duyệt: extraction độc lập, không có ảnh, không thay thế bản nào."""
    state = request.app.state
    if not body.text.strip():
        raise api_error("invalid_request", "Text không được rỗng")
    prompt = resolve_prompt(state, body.prompt_id)
    extraction_id = uuid4().hex
    state.extractions.create(extraction_id, prompt.id, MODE_LLM_ONLY, [],
                             ocr_raw=body.text, ocr_clean=body.text)
    return _accepted(extraction_id)
