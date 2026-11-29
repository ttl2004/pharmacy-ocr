"""Hàm dùng chung cho các route."""
import logging

from ..runtime_config import RuntimeConfig, RuntimeConfigInvalidError, RuntimeConfigUnavailableError
from .errors import api_error

logger = logging.getLogger(__name__)


def load_runtime_config_or_503(state) -> RuntimeConfig:
    """Đọc cấu hình runtime cho một request; lỗi đọc hoặc dữ liệu sai đều trả 503 `config_unavailable`.

    Chi tiết chỉ vào log (message của hai lớp lỗi không chứa giá trị nhạy cảm).
    """
    try:
        return state.runtime_config.load()
    except (RuntimeConfigUnavailableError, RuntimeConfigInvalidError) as e:
        logger.error("Không dùng được cấu hình OCR: %s", e)
        raise api_error("config_unavailable", "Cấu hình OCR tạm thời không đọc được") from e


def resolve_prompt(state, prompt_id: int | None):
    """Id không tồn tại thì báo not_found; None thì dùng prompt đang kích hoạt."""
    if prompt_id is None:
        return state.prompts.get_active()
    prompt = state.prompts.get(prompt_id)
    if prompt is None:
        raise api_error("not_found", f"Không tìm thấy prompt {prompt_id}")
    return prompt
