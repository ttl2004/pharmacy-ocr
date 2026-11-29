"""Đưa ảnh extraction đang nằm trên đĩa (STORAGE_DIR) lên kho S3/MinIO.

Chạy: python tools/upload_images_to_s3.py
Cần S3_ENDPOINT và các biến S3_*. Chạy lại được: ảnh đã có trên kho thì bỏ qua. Không xoá file gốc.
"""
import sys

from ocr_baseline.config import get_settings
from ocr_baseline.images import create_image_store


def main() -> None:
    settings = get_settings()
    if not settings.s3_endpoint:
        sys.exit("Chưa đặt S3_ENDPOINT, không có kho để tải lên")
    store = create_image_store(settings)
    uploaded = skipped = 0
    for path in sorted(settings.storage_dir.rglob("*.webp")):
        key = path.relative_to(settings.storage_dir).as_posix()
        if store.exists(key):
            skipped += 1
            continue
        store.put(key, path.read_bytes())
        uploaded += 1
    print(f"Thư mục: {settings.storage_dir}")
    print(f"Đã tải lên {uploaded} ảnh, bỏ qua {skipped} ảnh đã có")


if __name__ == "__main__":
    main()
