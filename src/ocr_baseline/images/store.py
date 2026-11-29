"""Lưu, sao chép, xoá, đọc ảnh của một extraction: key <id>/<index>.webp trong ImageStore."""
from ..storage.models import ImageRecord
from .backends import ImageStore
from .optimize import OptimizedImage


def save_images(store: ImageStore, extraction_id: str, images: list[OptimizedImage]) -> list[ImageRecord]:
    records = []
    for index, image in enumerate(images):
        key = f"{extraction_id}/{index}.webp"
        store.put(key, image.data)
        records.append(ImageRecord(
            index=index,
            path=key,
            width=image.width,
            height=image.height,
            bytes=len(image.data),
        ))
    return records


def copy_images(store: ImageStore, src_id: str, dst_id: str, records: list[ImageRecord]) -> list[ImageRecord]:
    """Sao chép ảnh của extraction gốc sang extraction mới (chạy lại). Thiếu ảnh nguồn -> FileNotFoundError."""
    copied = []
    for record in records:
        key = f"{dst_id}/{record.index}.webp"
        store.copy(record.path, key)
        copied.append(ImageRecord(
            index=record.index,
            path=key,
            width=record.width,
            height=record.height,
            bytes=record.bytes,
        ))
    return copied


def delete_images(store: ImageStore, extraction_id: str) -> None:
    store.delete_prefix(f"{extraction_id}/")


def read_image(store: ImageStore, record: ImageRecord) -> bytes | None:
    return store.get(record.path)
