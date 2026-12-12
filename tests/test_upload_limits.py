import io
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from ocr_baseline.api.errors import install_error_handlers
from ocr_baseline.api.request_guard import install_request_guard
from ocr_baseline.api.routes_create_extraction import router as create_router
from ocr_baseline.api.routes_extractions import router
from ocr_baseline.images import DiskImageStore
from ocr_baseline.runtime_config import RuntimeConfigInvalidError, parse_runtime_config_rows


@pytest.fixture
def rows():
    return {
        "ocr.engine": "vision",
        "ocr.vision.api_key": None,
        "ocr.vision.timeout_seconds": 1,
        "ocr.extraction.provider": "deepseek",
        "ocr.extraction.model": "deepseek-chat",
        "ocr.extraction.base_url": "https://example.test",
        "ocr.extraction.api_key": None,
        "ocr.extraction.timeout_seconds": 1,
        "ocr.section_split.enabled": False,
        "ocr.section_split.min_found": 1,
        "ocr.image.max_side": 800,
        "ocr.image.quality": 80,
        "ocr.feedback.minor_edit_threshold": 0.1,
        "ocr.upload.max_images": 1,
        "ocr.upload.max_image_mb": 1,
        # Mặc định 20 MB sẽ nâng giới hạn body của bộ chặn request lên trên cỡ request thử.
        "ocr.upload.max_document_mb": 1,
    }


@pytest.mark.parametrize(("key", "invalid"), [
    ("ocr.upload.max_images", 0), ("ocr.upload.max_images", 1001),
    ("ocr.upload.max_images", 1.5), ("ocr.upload.max_image_mb", True),
    ("ocr.upload.max_image_mb", 0), ("ocr.upload.max_image_mb", 8589934592),
])
def test_invalid_upload_limits(rows, key, invalid):
    rows[key] = invalid
    with pytest.raises(RuntimeConfigInvalidError, match=key):
        parse_runtime_config_rows(rows)


def test_max_tokens_is_optional_with_default(rows):
    assert parse_runtime_config_rows(rows).extraction_max_tokens == 16000


@pytest.mark.parametrize("value", [4000, 32000, 64000])
def test_max_tokens_is_read_from_rows(rows, value):
    rows["ocr.extraction.max_tokens"] = value
    assert parse_runtime_config_rows(rows).extraction_max_tokens == value


@pytest.mark.parametrize("invalid", [3999, 64001, 16000.5, "16000", True, None])
def test_invalid_max_tokens(rows, invalid):
    rows["ocr.extraction.max_tokens"] = invalid
    with pytest.raises(RuntimeConfigInvalidError, match="ocr.extraction.max_tokens"):
        parse_runtime_config_rows(rows)


@pytest.fixture
def client(rows, tmp_path):
    app = FastAPI()
    install_error_handlers(app)
    install_request_guard(app, SimpleNamespace(api_key="test-key"))
    app.include_router(create_router, prefix="/api/v1")
    app.include_router(router, prefix="/api/v1")
    app.state.runtime_config = Mock()
    app.state.runtime_config.load.side_effect = lambda: parse_runtime_config_rows(rows)
    app.state.prompts = Mock()
    app.state.prompts.get_active.return_value.id = 1
    app.state.extractions = Mock()
    app.state.images = DiskImageStore(tmp_path)
    with TestClient(app, headers={"X-API-Key": "test-key"}) as client:
        yield client


def test_limits_refresh_between_uploads(client, rows):
    buf = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buf, "PNG")
    limit = 1024 * 1024
    image = buf.getvalue().ljust(limit, b"\0")
    part = ("images[]", ("image.png", image, "image/png"))
    path = "/api/v1/extractions"

    assert client.post(path, files=[part]).status_code == 202
    too_many = client.post(path, files=[part, ("images[]", ("2.png", buf.getvalue()))])
    assert too_many.status_code == 400
    assert too_many.json()["error"]["code"] == "too_many_images"
    bigger = ("images[]", ("large.png", image + b"x", "image/png"))
    too_large = client.post(path, files=[bigger])
    assert too_large.status_code == 413
    assert too_large.json()["error"]["code"] == "image_too_large"

    rows.update({"ocr.upload.max_images": 2, "ocr.upload.max_image_mb": 2})
    assert client.post(path, files=[part, bigger]).status_code == 202
    assert client.app.state.runtime_config.load.call_count == 4


def test_body_guard_uses_current_limits_before_parsing(client, rows):
    path = "/api/v1/extractions"
    headers = {"Content-Length": str(2 * 1024 * 1024 + 1)}
    assert client.post(path, headers=headers).status_code == 413
    rows["ocr.upload.max_images"] = 2
    assert client.post(path, headers=headers).status_code == 422


def test_invalid_config_returns_503_after_authentication(client, rows):
    del rows["ocr.upload.max_image_mb"]
    path = "/api/v1/extractions"
    assert client.post(path, headers={"X-API-Key": "wrong"}).status_code == 401
    client.app.state.runtime_config.load.assert_not_called()
    unavailable = client.post(path)
    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["code"] == "config_unavailable"
