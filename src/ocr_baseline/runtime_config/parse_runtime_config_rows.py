"""Chuyển các hàng {key: value} của view ocr_settings thành RuntimeConfig đã kiểm kiểu và miền giá trị.

Không kiểm miền của `ocr.engine` và `ocr.extraction.provider` ở đây: hai giá trị đó được kiểm lúc dùng
(tạo engine, gọi LLM) để một giá trị sai chỉ làm job lỗi, không chặn request upload hay feedback.
"""
from typing import Any, Callable

from .runtime_config_types import RuntimeConfig, RuntimeConfigInvalidError, RuntimeConfigUnavailableError

_STRING, _INTEGER, _NUMBER, _BOOLEAN = "string", "integer", "number", "boolean"


def _positive(v: float) -> bool:
    return v > 0


# key -> (tên field của RuntimeConfig, kiểu, cho phép null, điều kiện miền giá trị hoặc None, mô tả điều kiện)
_KEY_SPECS: dict[str, tuple[str, str, bool, Callable[[Any], bool] | None, str]] = {
    "ocr.engine": ("engine", _STRING, False, None, ""),
    "ocr.vision.api_key": ("vision_api_key", _STRING, True, None, ""),
    "ocr.vision.timeout_seconds": ("vision_timeout", _NUMBER, False, _positive, "> 0"),
    "ocr.extraction.provider": ("extraction_provider", _STRING, False, None, ""),
    "ocr.extraction.model": ("extraction_model", _STRING, False, None, ""),
    "ocr.extraction.base_url": ("extraction_base_url", _STRING, False, None, ""),
    "ocr.extraction.api_key": ("extraction_api_key", _STRING, True, None, ""),
    "ocr.extraction.timeout_seconds": ("extraction_timeout", _NUMBER, False, _positive, "> 0"),
    "ocr.section_split.enabled": ("section_split_enabled", _BOOLEAN, False, None, ""),
    "ocr.section_split.min_found": ("section_min_found", _INTEGER, False, lambda v: v >= 1, ">= 1"),
    "ocr.upload.max_images": ("max_images", _INTEGER, False, lambda v: 1 <= v <= 1000, "trong 1..1000"),
    "ocr.upload.max_image_mb": ("max_image_mb", _INTEGER, False, lambda v: 1 <= v <= 8589934591,
                                "trong 1..8589934591"),
    "ocr.image.max_side": ("image_max_side", _INTEGER, False, _positive, "> 0"),
    "ocr.image.quality": ("image_quality", _INTEGER, False, lambda v: 1 <= v <= 100, "trong 1..100"),
    "ocr.feedback.minor_edit_threshold": ("minor_edit_threshold", _NUMBER, False, lambda v: 0 <= v <= 1,
                                          "trong 0..1"),
    "ocr.upload.max_document_mb": ("max_document_mb", _INTEGER, False, lambda v: 1 <= v <= 100, "trong 1..100"),
    "ocr.upload.max_pdf_pages": ("max_pdf_pages", _INTEGER, False, lambda v: 1 <= v <= 500, "trong 1..500"),
    "ocr.extraction.max_tokens": ("extraction_max_tokens", _INTEGER, False, lambda v: 4000 <= v <= 64000,
                                  "trong 4000..64000"),
}

# Key được phép chưa có trong DB (RuntimeConfig có mặc định): không phụ thuộc thứ tự deploy với backend
_OPTIONAL_KEYS = frozenset({"ocr.upload.max_document_mb", "ocr.upload.max_pdf_pages",
                            "ocr.extraction.max_tokens"})


def _coerce(key: str, kind: str, nullable: bool, raw: Any) -> Any:
    """Đổi giá trị JSON sang kiểu Python của field. Lỗi chỉ nêu key và kiểu, không nêu giá trị."""
    if kind == _STRING:
        if isinstance(raw, str):
            text = raw.strip()
            if text:
                return text
            if nullable:
                return None  # chuỗi rỗng ở khóa bí mật = chưa cấp
            raise RuntimeConfigInvalidError(f"{key} không được rỗng")
    # bool là lớp con của int trong Python: phải loại riêng để `true` không lọt vào key số.
    elif kind == _INTEGER:
        if isinstance(raw, int) and not isinstance(raw, bool):
            return raw
        if isinstance(raw, float) and raw.is_integer():
            return int(raw)
    elif kind == _NUMBER:
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            return float(raw)
    elif kind == _BOOLEAN:
        if isinstance(raw, bool):
            return raw
    raise RuntimeConfigInvalidError(f"{key} sai kiểu, cần {kind}")


def parse_runtime_config_rows(rows: dict[str, Any]) -> RuntimeConfig:
    """Kiểm đủ các key, kiểu và miền giá trị. View rỗng = chưa seed -> coi là chưa khả dụng (thử lại sau)."""
    if not rows:
        raise RuntimeConfigUnavailableError("Chưa có cấu hình OCR trong DB (chưa seed)")
    values: dict[str, Any] = {}
    for key, (name, kind, nullable, check, check_text) in _KEY_SPECS.items():
        if key not in rows:
            if key in _OPTIONAL_KEYS:
                continue
            raise RuntimeConfigInvalidError(f"Thiếu key {key}")
        raw = rows[key]
        if raw is None:
            if not nullable:
                raise RuntimeConfigInvalidError(f"{key} không được để null")
            values[name] = None
            continue
        value = _coerce(key, kind, nullable, raw)
        if value is not None and check is not None and not check(value):
            raise RuntimeConfigInvalidError(f"{key} phải {check_text}")
        values[name] = value
    return RuntimeConfig(**values)
