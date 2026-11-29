"""Gửi text OCR cho LLM (DeepSeek, API tương thích OpenAI) để tách thành các cột theo profile."""
import json
import time
from functools import lru_cache

from ..constants import IMPLEMENTED_EXTRACTION_PROVIDERS
from ..profiles import Profile
from ..runtime_config import RuntimeConfig


class LlmError(RuntimeError):
    """Lỗi của riêng lần gọi này (JSON hỏng, output bị cắt...) -> ghi lỗi, xử lý tiếp ảnh khác."""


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

    api_key = config.extraction_api_key
    client = _client(api_key, config.extraction_base_url, config.extraction_timeout)

    def redact(error: Exception) -> str:
        """Message lỗi của provider ghi vào job: che khóa phòng khi bị lặp lại trong phản hồi."""
        return str(error).replace(api_key, "***")

    start = time.perf_counter()
    try:
        resp = client.chat.completions.create(
            model=config.extraction_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f'Văn bản OCR:\n"""\n{ocr_text}\n"""\n\nTrả về JSON.'},
            ],
            response_format={"type": "json_object"},
            temperature=0,
            max_tokens=8000,
        )
    except (openai.AuthenticationError, openai.PermissionDeniedError) as e:
        raise LlmUnavailableError(f"DeepSeek API key không hợp lệ hoặc không có quyền: {redact(e)}") from None
    except openai.APIConnectionError as e:
        raise LlmUnavailableError(f"Không kết nối được DeepSeek API: {redact(e)}") from None
    except openai.RateLimitError as e:
        raise LlmUnavailableError(f"DeepSeek API: vượt giới hạn hoặc hết số dư: {redact(e)}") from None
    except openai.APIStatusError as e:
        if e.status_code == 402:  # hết số dư
            raise LlmUnavailableError(f"DeepSeek API: tài khoản hết số dư: {redact(e)}") from None
        raise LlmError(f"DeepSeek API lỗi HTTP {e.status_code}: {redact(e)}") from None

    choice = resp.choices[0]
    if choice.finish_reason == "length":
        raise LlmError("Output của LLM bị cắt do quá dài (max_tokens)")

    content = choice.message.content or ""
    try:
        raw = json.loads(content)
    except json.JSONDecodeError as e:
        raise LlmError(f"LLM trả về JSON không hợp lệ: {e}\n{content[:300]}") from e

    info = {
        "seconds": round(time.perf_counter() - start, 2),
        "prompt_tokens": resp.usage.prompt_tokens if resp.usage else None,
        "completion_tokens": resp.usage.completion_tokens if resp.usage else None,
        "model": config.extraction_model,
    }
    return profile.normalize(raw), info
