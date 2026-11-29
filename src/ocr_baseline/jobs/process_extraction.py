"""Xử lý một extraction: ảnh -> OCR -> làm sạch -> LLM -> lưu kết quả."""
import logging
import threading
from typing import Callable

from ..config import Settings
from ..constants import ENGINE_VISION, MODE_FULL
from ..extraction import LlmError
from ..images import ImageStore, create_image_store, decode_image, read_image
from ..ocr import OcrError, create_engine
from ..pipeline import build_result, run_ocr
from ..runtime_config import RuntimeConfig
from ..storage import ExtractionRepository, PromptRepository
from ..text import clean_ocr_text

logger = logging.getLogger(__name__)

# Mỗi thread worker giữ cache engine riêng {method: (tham số, engine)}, vì engine local không an toàn khi dùng
# chung thread.
_local = threading.local()


def _engine_params(method: str, config: RuntimeConfig) -> tuple:
    """Tham số khởi tạo đọc từ cấu hình runtime; đổi thì engine phải tạo lại (local chỉ phụ thuộc env)."""
    if method == ENGINE_VISION:
        return (config.vision_api_key, config.vision_timeout)
    return ()


def _engine_getter(settings: Settings) -> Callable[[str, RuntimeConfig], object]:
    """Trả hàm lấy engine theo tên từ cache của thread hiện tại, tạo lười khi dùng lần đầu hoặc khi tham số đổi."""
    def get_engine(method: str, config: RuntimeConfig):
        cache = getattr(_local, "engines", None)
        if cache is None:
            cache = _local.engines = {}
        params = _engine_params(method, config)
        if method not in cache or cache[method][0] != params:
            # Tạo lỗi (vd OcrUnavailableError) thì chưa gán vào cache nên lần sau sẽ thử lại
            cache[method] = (params, create_engine(method, settings, config))
        return cache[method][1]
    return get_engine


def make_handler(settings: Settings, extractions: ExtractionRepository, prompts: PromptRepository,
                 images: ImageStore | None = None) -> Callable[[str, RuntimeConfig], None]:
    """Tạo handler nhận id extraction và snapshot cấu hình.

    OcrError/LlmError ghi thành failed; lỗi khác để JobRunner xử lý.
    """
    get_engine = _engine_getter(settings)
    store = images or create_image_store(settings)

    def handle(id: str, config: RuntimeConfig) -> None:
        row = extractions.get(id)
        if row is None:
            logger.info("Extraction %s không còn tồn tại, bỏ qua", id)
            return
        prompt = prompts.get(row.prompt_id)
        if prompt is None:
            extractions.mark_failed(id, "Không tìm thấy prompt")
            return
        try:
            if row.mode == MODE_FULL:
                contents = [read_image(store, rec) for rec in extractions.list_images(id)]
                if any(content is None for content in contents):
                    extractions.mark_failed(id, "Thiếu file ảnh")
                    return
                outcome = run_ocr([decode_image(content) for content in contents], config,
                                  lambda method: get_engine(method, config))
                ocr_clean = clean_ocr_text(outcome.raw)
                extractions.mark_ocr(id, outcome.engine, outcome.raw, ocr_clean)
            else:
                # llm_only: dùng lại text đã chép lúc rerun
                ocr_clean = row.ocr_clean or ""
            if not ocr_clean.strip():
                extractions.mark_failed(id, "OCR không đọc được chữ nào")
                return
            result, llm_model = build_result(ocr_clean, prompt, config)
            extractions.mark_succeeded(id, llm_model, result)
        except (OcrError, LlmError) as e:
            extractions.mark_failed(id, str(e))

    return handle
