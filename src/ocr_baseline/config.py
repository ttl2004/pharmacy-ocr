"""Cấu hình đọc từ file .env.

Mọi nơi trong code lấy cấu hình qua `get_settings()`, không đọc os.environ trực tiếp.
"""
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]


def _default_threads() -> int:
    # Dùng hết số luồng logic thường CHẬM hơn (hyper-threading, nhân E).
    # Mặc định: một nửa số luồng, tối đa 4.
    cpu_count = os.cpu_count() or 2
    return max(1, min(4, cpu_count // 2))


def _to_bool(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes")


@dataclass(frozen=True)
class Settings:
    # Bảo vệ API: bắt buộc, rỗng thì service không khởi động
    api_key: str

    # DSN PostgreSQL (tài khoản chỉ đọc view ocr_settings) chứa cấu hình runtime nhóm "ocr"; bắt buộc
    config_database_url: str

    # Đường dẫn
    data_dir: Path
    db_path: Path
    storage_dir: Path      # nơi lưu ảnh đã tối ưu của từng extraction
    models_dir: Path       # model VietOCR

    # OCR local
    ocr_threads: int
    ocr_enable_mkldnn: bool
    ocr_det_limit_side: int

    # Hàng đợi / worker
    worker_count: int
    worker_poll_seconds: float

    # Giới hạn ảnh tải lên
    max_images: int
    max_image_bytes: int

    # Kho ảnh S3/MinIO; s3_endpoint rỗng = lưu đĩa ở storage_dir
    s3_endpoint: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_bucket: str = ""
    s3_region: str = "us-east-1"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv(ROOT_DIR / ".env")
    env = os.getenv
    data_dir = Path(env("DATA_DIR", str(ROOT_DIR / "data")))
    return Settings(
        api_key=env("OCR_SERVICE_API_KEY", "").strip(),
        config_database_url=env("OCR_CONFIG_DATABASE_URL", "").strip(),
        data_dir=data_dir,
        db_path=Path(env("DB_PATH", str(data_dir / "ocr_service.db"))),
        storage_dir=Path(env("STORAGE_DIR", str(data_dir / "extractions"))),
        models_dir=Path(env("MODELS_DIR", str(ROOT_DIR / "models"))),
        ocr_threads=int(env("OCR_THREADS", "0")) or _default_threads(),
        ocr_enable_mkldnn=_to_bool(env("OCR_ENABLE_MKLDNN", "true")),
        ocr_det_limit_side=int(env("OCR_DET_LIMIT_SIDE", "1600")),
        worker_count=int(env("WORKER_COUNT", "1")),
        worker_poll_seconds=float(env("WORKER_POLL_SECONDS", "1.0")),
        max_images=int(env("MAX_IMAGES", "20")),
        max_image_bytes=int(env("MAX_IMAGE_MB", "5")) * 1024 * 1024,
        s3_endpoint=env("S3_ENDPOINT", "").strip(),
        s3_access_key=env("S3_ACCESS_KEY", "").strip(),
        s3_secret_key=env("S3_SECRET_KEY", "").strip(),
        s3_bucket=env("S3_BUCKET", "").strip(),
        s3_region=env("S3_REGION", "").strip() or "us-east-1",
    )
