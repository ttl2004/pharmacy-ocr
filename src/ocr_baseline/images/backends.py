"""Nơi chứa ảnh đã tối ưu: đĩa (mặc định) hoặc kho S3/MinIO khi có S3_ENDPOINT.

Key dạng <extractionId>/<index>.webp, trùng cột `path` trong SQLite nên đổi kho không phải sửa dữ liệu.
S3 lỗi thì ném lỗi ra ngoài, không âm thầm ghi xuống đĩa.
"""
import logging
import shutil
from pathlib import Path
from typing import Protocol

from ..config import Settings
from ..constants import IMAGE_CONTENT_TYPE

logger = logging.getLogger(__name__)

_MISSING_CODES = ("NoSuchKey", "404", "NotFound")


class ImageStore(Protocol):
    def put(self, key: str, data: bytes, content_type: str = IMAGE_CONTENT_TYPE) -> None: ...

    def get(self, key: str) -> bytes | None:
        """None khi không có ảnh."""

    def exists(self, key: str) -> bool: ...

    def copy(self, src_key: str, dst_key: str) -> None:
        """FileNotFoundError khi thiếu ảnh nguồn."""

    def delete_prefix(self, prefix: str) -> None:
        """Xoá mọi ảnh dưới prefix; lỗi chỉ ghi log."""


class DiskImageStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, key: str, data: bytes, content_type: str = IMAGE_CONTENT_TYPE) -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get(self, key: str) -> bytes | None:
        path = self.root / key
        return path.read_bytes() if path.is_file() else None

    def exists(self, key: str) -> bool:
        return (self.root / key).is_file()

    def copy(self, src_key: str, dst_key: str) -> None:
        target = self.root / dst_key
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.root / src_key, target)

    def delete_prefix(self, prefix: str) -> None:
        # Prefix rỗng sẽ xoá cả kho
        if prefix.strip("/"):
            shutil.rmtree(self.root / prefix, ignore_errors=True)


class S3ImageStore:
    def __init__(self, settings: Settings):
        # Import chậm: chạy bằng đĩa thì không cần boto3
        import boto3
        from botocore.config import Config

        self.bucket = settings.s3_bucket
        # Client boto3 dùng chung được giữa các thread worker
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=5,
                read_timeout=30,
                retries={"max_attempts": 2, "mode": "standard"},
                # Không phải kho S3 nào cũng hiểu checksum mặc định mới của SDK
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )

    def put(self, key: str, data: bytes, content_type: str = IMAGE_CONTENT_TYPE) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def get(self, key: str) -> bytes | None:
        from botocore.exceptions import ClientError

        try:
            return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except ClientError as e:
            if e.response["Error"]["Code"] in _MISSING_CODES:
                return None
            raise

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] in _MISSING_CODES:
                return False
            raise

    def copy(self, src_key: str, dst_key: str) -> None:
        from botocore.exceptions import ClientError

        try:
            self.client.copy_object(Bucket=self.bucket, Key=dst_key,
                                    CopySource={"Bucket": self.bucket, "Key": src_key})
        except ClientError as e:
            if e.response["Error"]["Code"] in _MISSING_CODES:
                raise FileNotFoundError(src_key) from e
            raise

    def delete_prefix(self, prefix: str) -> None:
        if not prefix.strip("/"):
            return
        try:
            pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix)
            for page in pages:
                for item in page.get("Contents", []):
                    self.client.delete_object(Bucket=self.bucket, Key=item["Key"])
        except Exception:
            # Dọn dẹp thất bại không được che lỗi gốc; ảnh mồ côi chỉ tốn chỗ
            logger.warning("Không xoá được ảnh dưới %s", prefix, exc_info=True)


def create_image_store(settings: Settings) -> ImageStore:
    """S3 khi có S3_ENDPOINT, ngược lại lưu đĩa ở storage_dir."""
    if not settings.s3_endpoint:
        return DiskImageStore(settings.storage_dir)
    required = {
        "S3_ACCESS_KEY": settings.s3_access_key,
        "S3_SECRET_KEY": settings.s3_secret_key,
        "S3_BUCKET": settings.s3_bucket,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise RuntimeError(f"S3_ENDPOINT yêu cầu thêm: {', '.join(missing)}")
    return S3ImageStore(settings)
