"""Đọc / ghi bảng extractions và extraction_images (kiêm hàng đợi công việc)."""
import json
from pathlib import Path

from ..constants import STATUS_FAILED, STATUS_QUEUED, STATUS_RUNNING, STATUS_SUCCEEDED
from .database import connect, now_iso, write_transaction
from .models import ExtractionRow, ImageRecord


def _row_to_extraction(row) -> ExtractionRow:
    result = row["result_json"]
    return ExtractionRow(
        id=row["id"], status=row["status"], error=row["error"], mode=row["mode"],
        rerun_of=row["rerun_of"], superseded_by=row["superseded_by"], prompt_id=row["prompt_id"],
        engine=row["engine"], llm_model=row["llm_model"], ocr_raw=row["ocr_raw"],
        ocr_clean=row["ocr_clean"], result=json.loads(result) if result else None,
        created_at=row["created_at"], updated_at=row["updated_at"],
        started_at=row["started_at"], finished_at=row["finished_at"],
        text_only=bool(row["text_only"]), document_kind=row["document_kind"],
        document_path=row["document_path"], extraction_method=row["extraction_method"],
        pages=json.loads(row["pages_json"]) if row["pages_json"] else None,
        llm_prompt_tokens=row["llm_prompt_tokens"], llm_completion_tokens=row["llm_completion_tokens"],
        llm_cost_usd=row["llm_cost_usd"])


class ExtractionRepository:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)

    def create(self, id: str, prompt_id: int, mode: str, images: list[ImageRecord], *,
               rerun_of: str | None = None, engine: str | None = None,
               ocr_raw: str | None = None, ocr_clean: str | None = None, text_only: bool = False,
               document_kind: str | None = None, document_path: str | None = None) -> None:
        """Tạo extraction ở trạng thái queued. Có rerun_of thì đánh dấu bản cũ bị thay thế (cùng transaction)."""
        now = now_iso()
        with write_transaction(self.db_path) as conn:
            conn.execute(
                "INSERT INTO extractions (id, status, mode, rerun_of, prompt_id, engine, ocr_raw, ocr_clean, "
                "text_only, document_kind, document_path, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (id, STATUS_QUEUED, mode, rerun_of, prompt_id, engine, ocr_raw, ocr_clean,
                 int(text_only), document_kind, document_path, now, now))
            conn.executemany(
                "INSERT INTO extraction_images (extraction_id, idx, path, width, height, bytes) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(id, i.index, i.path, i.width, i.height, i.bytes) for i in images])
            if rerun_of:
                conn.execute("UPDATE extractions SET superseded_by = ?, updated_at = ? WHERE id = ?",
                             (id, now, rerun_of))

    def get(self, id: str) -> ExtractionRow | None:
        with connect(self.db_path) as conn:
            row = conn.execute("SELECT * FROM extractions WHERE id = ?", (id,)).fetchone()
        return _row_to_extraction(row) if row else None

    def list_images(self, id: str) -> list[ImageRecord]:
        with connect(self.db_path) as conn:
            rows = conn.execute("SELECT * FROM extraction_images WHERE extraction_id = ? ORDER BY idx",
                                (id,)).fetchall()
        return [ImageRecord(index=r["idx"], path=r["path"], width=r["width"], height=r["height"],
                            bytes=r["bytes"]) for r in rows]

    def claim_next(self) -> str | None:
        """Lấy bản queued cũ nhất, đổi sang running. An toàn khi nhiều worker thread.

        Mỗi lệnh gọi mở kết nối riêng; BEGIN IMMEDIATE lấy khoá ghi trước khi SELECT, nên hai thread
        không thể cùng chọn một bản (thread sau chờ busy_timeout rồi thấy bản đó đã running).
        """
        with write_transaction(self.db_path) as conn:
            row = conn.execute("SELECT id FROM extractions WHERE status = ? ORDER BY created_at, rowid LIMIT 1",
                               (STATUS_QUEUED,)).fetchone()
            if row is None:
                return None
            now = now_iso()
            conn.execute("UPDATE extractions SET status = ?, started_at = ?, updated_at = ? WHERE id = ?",
                         (STATUS_RUNNING, now, now, row["id"]))
            return row["id"]

    def requeue_running(self) -> int:
        """Đưa các bản running (do service tắt đột ngột) về queued. Trả về số bản đã đưa lại."""
        with connect(self.db_path) as conn:
            cur = conn.execute("UPDATE extractions SET status = ?, started_at = NULL, updated_at = ? "
                               "WHERE status = ?", (STATUS_QUEUED, now_iso(), STATUS_RUNNING))
            return cur.rowcount

    def mark_ocr(self, id: str, engine: str | None, ocr_raw: str, ocr_clean: str,
                 method: str | None = None, pages: list | None = None) -> None:
        with connect(self.db_path) as conn:
            conn.execute("UPDATE extractions SET engine = ?, ocr_raw = ?, ocr_clean = ?, extraction_method = ?, "
                         "pages_json = ?, updated_at = ? WHERE id = ?",
                         (engine, ocr_raw, ocr_clean, method, json.dumps(pages) if pages else None, now_iso(), id))

    def mark_text_succeeded(self, id: str) -> None:
        """Xong job chỉ trích text: không có result."""
        now = now_iso()
        with connect(self.db_path) as conn:
            conn.execute("UPDATE extractions SET status = ?, error = NULL, finished_at = ?, updated_at = ? "
                         "WHERE id = ?", (STATUS_SUCCEEDED, now, now, id))

    def mark_succeeded(self, id: str, llm_model: str, result: dict, usage: dict | None = None) -> None:
        usage = usage or {}
        now = now_iso()
        with connect(self.db_path) as conn:
            conn.execute("UPDATE extractions SET status = ?, error = NULL, llm_model = ?, result_json = ?, "
                         "llm_prompt_tokens = ?, llm_completion_tokens = ?, llm_cost_usd = ?, "
                         "finished_at = ?, updated_at = ? WHERE id = ?",
                         (STATUS_SUCCEEDED, llm_model, json.dumps(result, ensure_ascii=False),
                          usage.get("prompt_tokens"), usage.get("completion_tokens"), usage.get("cost_usd"),
                          now, now, id))

    def mark_failed(self, id: str, error: str, usage: dict | None = None) -> None:
        usage = usage or {}
        now = now_iso()
        with connect(self.db_path) as conn:
            conn.execute("UPDATE extractions SET status = ?, error = ?, llm_model = ?, "
                         "llm_prompt_tokens = ?, llm_completion_tokens = ?, llm_cost_usd = ?, "
                         "finished_at = ?, updated_at = ? WHERE id = ?",
                         (STATUS_FAILED, error, usage.get("model"), usage.get("prompt_tokens"),
                          usage.get("completion_tokens"), usage.get("cost_usd"), now, now, id))

    def delete(self, id: str) -> None:
        """Xoá extraction; ảnh và feedback tự xoá theo ON DELETE CASCADE.

        Bản cũ từng bị bản này thay thế được mở lại (superseded_by = NULL) trong cùng transaction.
        """
        with write_transaction(self.db_path) as conn:
            conn.execute("UPDATE extractions SET superseded_by = NULL WHERE superseded_by = ?", (id,))
            conn.execute("DELETE FROM extractions WHERE id = ?", (id,))
