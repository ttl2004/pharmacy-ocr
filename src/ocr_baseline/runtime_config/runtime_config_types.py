"""Kiểu dữ liệu của cấu hình runtime nhóm "ocr" (bảng system_settings của backend).

Khác `Settings` (env, chỉ áp dụng lúc khởi động): bộ giá trị này đọc lại theo từng job hoặc từng request,
nên người vận hành đổi bằng SQL là job sau dùng ngay, không phải restart.
"""
from dataclasses import dataclass, field


class RuntimeConfigUnavailableError(RuntimeError):
    """Không đọc được cấu hình: mất kết nối DB, lỗi SQL (kể cả view chưa tạo), pool hết thời gian chờ, view rỗng.

    Lỗi tạm thời: worker chờ rồi thử lại (job vẫn queued), request trả 503.
    """


class RuntimeConfigInvalidError(ValueError):
    """Đọc được nhưng dữ liệu sai: thiếu key, null ở key bắt buộc, sai kiểu, ngoài miền.

    Message chỉ chứa tên key và kiểu cần có, không bao giờ chứa giá trị (có thể là khóa bí mật).
    """


@dataclass(frozen=True)
class RuntimeConfig:
    """Một snapshot cấu hình. Hai khóa API để repr=False để không lộ khi log hay in object."""
    engine: str
    vision_api_key: str | None = field(repr=False)
    vision_timeout: float
    extraction_provider: str
    extraction_model: str
    extraction_base_url: str
    extraction_api_key: str | None = field(repr=False)
    extraction_timeout: float
    section_split_enabled: bool
    section_min_found: int
    max_images: int
    max_image_mb: int
    image_max_side: int
    image_quality: int
    minor_edit_threshold: float
    # Giới hạn tài liệu HDSD (PDF/DOCX); key tuỳ chọn trong DB, thiếu thì dùng mặc định
    max_document_mb: int = 20
    max_pdf_pages: int = 30
    # Trần token câu trả lời khi trích trường; mặc định đủ cho đầu ra dài nhất đã đo (~6.200 token) kèm dự phòng.
    extraction_max_tokens: int = 16000

    @property
    def max_image_bytes(self) -> int:
        return self.max_image_mb * 1024 * 1024

    @property
    def max_document_bytes(self) -> int:
        return self.max_document_mb * 1024 * 1024
