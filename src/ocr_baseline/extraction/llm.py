"""Gửi text OCR cho LLM (OpenRouter/DeepSeek, API tương thích OpenAI) để tách thành các cột theo profile."""
import json
import time
from functools import lru_cache

from ..constants import IMPLEMENTED_EXTRACTION_PROVIDERS
from ..profiles import Profile
from ..runtime_config import RuntimeConfig

_PROVIDER_LABELS = {"openrouter": "OpenRouter", "deepseek": "DeepSeek API"}


def _provider_label(provider: str) -> str:
    return _PROVIDER_LABELS.get(provider, "LLM API")


def _usage_value(usage, name: str):
    """Đọc một trường trong `usage`; SDK đặt trường lạ (cost của OpenRouter) ở model_extra."""
    if usage is None:
        return None
    value = getattr(usage, name, None)
    if value is not None:
        return value
    extra = getattr(usage, "model_extra", None)
    if isinstance(extra, dict) and extra.get(name) is not None:
        return extra[name]
    dump = usage.model_dump() if hasattr(usage, "model_dump") else {}
    return dump.get(name) if isinstance(dump, dict) else None


class LlmError(RuntimeError):
    """Lỗi của riêng lần gọi này (JSON hỏng, output bị cắt...) -> ghi lỗi, xử lý tiếp ảnh khác.

    `usage` giữ số liệu lần gọi đã được provider tính tiền, để job lỗi vẫn ghi được chi phí.
    """

    def __init__(self, message: str, usage: dict | None = None):
        super().__init__(message)
        self.usage = usage


class LlmUnavailableError(LlmError):
    """LLM không dùng được (thiếu/sai key, mất mạng, hết tiền) -> dừng toàn bộ."""


@lru_cache(maxsize=4)
def _client(api_key: str, base_url: str, timeout: float):
    from openai import OpenAI

    return OpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=2)


def extract_fields(ocr_text: str, profile: Profile, system_prompt: str,
                   config: RuntimeConfig) -> tuple[dict, dict]:
    """Gửi text OCR với prompt đã chọn. Trả về (các cột đã chuẩn hoá theo profile, thông tin lần gọi)."""
    import openai

    if config.extraction_provider not in IMPLEMENTED_EXTRACTION_PROVIDERS:
        raise LlmUnavailableError(f"Provider trích xuất '{config.extraction_provider}' chưa được triển khai")
    if not config.extraction_api_key:
        raise LlmUnavailableError("Chưa cấp ocr.extraction.api_key trong cấu hình hệ thống")
    if not ocr_text.strip():
        raise LlmError("Text OCR rỗng, không có gì để trích xuất")
    if not system_prompt.strip():
        raise LlmError("Prompt rỗng")

    label = _provider_label(config.extraction_provider)
    extra_body = {"usage": {"include": True}} if config.extraction_provider == "openrouter" else None
    api_key = config.extraction_api_key
    client = _client(api_key, config.extraction_base_url, config.extraction_timeout)

    def redact(error: Exception) -> str:
        """Message lỗi của provider ghi vào job: che khóa phòng khi bị lặp lại trong phản hồi."""
        return str(error).replace(api_key, "***")

    start = time.perf_counter()
    try:
        kwargs = {"extra_body": extra_body} if extra_body else {}
        resp = client.chat.completions.create(
            model=config.extraction_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f'Văn bản OCR:\n"""\n{ocr_text}\n"""\n\nTrả về JSON.'},
            ],
            response_format={"type": "json_object"},
            temperature=0,
            max_tokens=8000,
            **kwargs,
        )
    except (openai.AuthenticationError, openai.PermissionDeniedError) as e:
        raise LlmUnavailableError(f"{label} key không hợp lệ hoặc không có quyền: {redact(e)}") from None
    except openai.APIConnectionError as e:
        raise LlmUnavailableError(f"Không kết nối được {label}: {redact(e)}") from None
    except openai.RateLimitError as e:
        raise LlmUnavailableError(f"{label}: vượt giới hạn hoặc hết số dư: {redact(e)}") from None
    except openai.APIStatusError as e:
        if e.status_code == 402:  # hết số dư
            raise LlmUnavailableError(f"{label}: tài khoản hết số dư: {redact(e)}") from None
        raise LlmError(f"{label} lỗi HTTP {e.status_code}: {redact(e)}") from None

    usage = resp.usage
    cost_usd = _usage_value(usage, "cost")
    try:
        cost_usd = float(cost_usd) if cost_usd is not None else None
    except (TypeError, ValueError):
        cost_usd = None
    info = {
        "seconds": round(time.perf_counter() - start, 2),
        "prompt_tokens": _usage_value(usage, "prompt_tokens"),
        "completion_tokens": _usage_value(usage, "completion_tokens"),
        "cost_usd": cost_usd,
        # OpenRouter có thể định tuyến sang model khác slug đã gửi: lấy model thật trong phản hồi.
        "model": getattr(resp, "model", None) or config.extraction_model,
    }

    choice = resp.choices[0]
    if choice.finish_reason == "length":
        raise LlmError("Output của LLM bị cắt do quá dài (max_tokens)", info)

    content = choice.message.content or ""
    try:
        raw = json.loads(content)
    except json.JSONDecodeError as e:
        raise LlmError(f"LLM trả về JSON không hợp lệ: {e}\n{content[:300]}", info) from e

    return profile.normalize(raw), info
