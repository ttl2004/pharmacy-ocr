"""Middleware chặn sớm: kiểm tra API key và kích thước body trước khi FastAPI parse multipart."""
import secrets

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from ..config import Settings
from .dependencies import load_runtime_config_or_503
from .errors import ERROR_STATUS, ApiError, _body

_API_PREFIX = "/api/v1"
_OVERHEAD_BYTES = 1024 * 1024  # dư cho các field form và boundary
_OTHER_REQUEST_MAX_BODY = 101 * 1024 * 1024  # giữ giới hạn cũ cho các API không nhận ảnh


def install_request_guard(app: FastAPI, settings: Settings) -> None:
    """Gắn middleware cho các đường dẫn /api/v1; dependency require_api_key vẫn giữ nguyên."""
    @app.middleware("http")
    async def _guard(request: Request, call_next):
        if request.url.path.startswith(_API_PREFIX):
            key = request.headers.get("X-API-Key")
            if key is None or not secrets.compare_digest(key.encode(), settings.api_key.encode()):
                return JSONResponse(status_code=ERROR_STATUS["unauthorized"],
                                    content=_body("unauthorized", "API key không hợp lệ"))
            max_body = _OTHER_REQUEST_MAX_BODY
            if request.method == "POST" and request.url.path.rstrip("/") == f"{_API_PREFIX}/extractions":
                try:
                    config = await run_in_threadpool(load_runtime_config_or_503, request.app.state)
                except ApiError as e:
                    return JSONResponse(status_code=e.status_code, content=_body(e.code, e.message))
                request.state.upload_config = config
                max_body = max(config.max_images * config.max_image_bytes,
                               config.max_document_bytes) + _OVERHEAD_BYTES
            length = request.headers.get("content-length")
            if length and length.isdigit() and int(length) > max_body:
                return JSONResponse(status_code=ERROR_STATUS["image_too_large"],
                                    content=_body("image_too_large", "Nội dung yêu cầu quá lớn"))
        return await call_next(request)
