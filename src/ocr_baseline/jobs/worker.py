"""Worker thread lấy job từ bảng extractions (queued) và chạy handler."""
import logging
import threading
from typing import Callable

from ..runtime_config import RuntimeConfig, RuntimeConfigInvalidError, RuntimeConfigUnavailableError
from ..storage.extraction_repository import ExtractionRepository

log = logging.getLogger(__name__)


class JobRunner:
    def __init__(self, repo: ExtractionRepository, handler: Callable[[str, RuntimeConfig], None],
                 worker_count: int, poll_seconds: float, load_config: Callable[[], RuntimeConfig]):
        self.repo = repo
        self.handler = handler
        self.worker_count = worker_count
        self.poll_seconds = poll_seconds
        self.load_config = load_config
        self._stop_event = threading.Event()
        self._threads: list[threading.Thread] = []
        self._started = False

    def start(self) -> None:
        """Đưa job running dở (service tắt giữa chừng) về queued rồi chạy các daemon thread."""
        if self._started:
            return
        self._started = True
        requeued = self.repo.requeue_running()
        log.info("Đã requeue %d job đang running dở", requeued)
        for i in range(self.worker_count):
            t = threading.Thread(target=self._loop, name=f"ocr-worker-{i}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, timeout: float = 10) -> None:
        """Báo dừng và chờ các thread kết thúc."""
        self._stop_event.set()
        for t in self._threads:
            t.join(timeout)
        self._threads = []
        self._started = False

    def _loop(self) -> None:
        config_down = False  # chỉ log lúc mất và lúc có lại, không log mỗi vòng poll
        logged_invalid: str | None = None
        while not self._stop_event.is_set():
            config: RuntimeConfig | None = None
            invalid: str | None = None
            try:
                # Chụp cấu hình TRƯỚC khi nhận job: đọc lỗi thì job vẫn queued.
                config = self.load_config()
            except RuntimeConfigInvalidError as e:
                invalid = str(e)
            except Exception as e:
                if not config_down:
                    if isinstance(e, RuntimeConfigUnavailableError):
                        log.warning("Chưa đọc được cấu hình, tạm không nhận job: %s", e)
                    else:
                        log.exception("Đọc cấu hình lỗi, tạm không nhận job")
                    config_down = True
                self._stop_event.wait(self.poll_seconds)
                continue
            if config_down:
                # WARNING để hiện cả khi service chưa cấu hình logging
                log.warning("Đã đọc lại được cấu hình, tiếp tục nhận job")
                config_down = False
            if invalid is not None and invalid != logged_invalid:
                log.warning("Cấu hình OCR không hợp lệ, job nhận được sẽ failed: %s", invalid)
            logged_invalid = invalid
            try:
                job_id = self.repo.claim_next()
            except Exception:
                # Lỗi DB tạm thời: ghi log rồi chờ poll tiếp, không để thread chết
                log.exception("claim_next lỗi")
                self._stop_event.wait(self.poll_seconds)
                continue
            if job_id is None:
                self._stop_event.wait(self.poll_seconds)
                continue
            if config is None:
                self._fail(job_id, f"Cấu hình OCR không hợp lệ: {invalid}")
            else:
                self._run_one(job_id, config)

    def _run_one(self, job_id: str, config: RuntimeConfig) -> None:
        try:
            self.handler(job_id, config)
        except Exception as e:
            log.exception("Job %s lỗi", job_id)
            self._fail(job_id, f"{type(e).__name__}: {e}")

    def _fail(self, job_id: str, reason: str) -> None:
        try:
            self.repo.mark_failed(job_id, reason)
        except Exception:
            log.exception("mark_failed lỗi cho job %s", job_id)
