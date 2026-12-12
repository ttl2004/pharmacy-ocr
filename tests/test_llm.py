import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
import openai
import pytest

from ocr_baseline.extraction import LlmError, LlmUnavailableError, extract_fields
from ocr_baseline.profiles import DRUG_PROFILE


def _config(provider="openrouter"):
    return SimpleNamespace(extraction_provider=provider, extraction_model="test-model",
                           extraction_base_url="https://example.test", extraction_api_key="test-key",
                           extraction_timeout=1.0, extraction_max_tokens=12345)


def _resp(content="{}", finish="stop", prompt=100, completion=20, cost=0.001):
    choice = SimpleNamespace(finish_reason=finish, message=SimpleNamespace(content=content))
    usage = SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion, cost=cost)
    return SimpleNamespace(choices=[choice], usage=usage, model="routed-model")


def _run(*results, provider="openrouter"):
    """Chạy extract_fields với client giả; trả về (mock create, hàm gọi)."""
    client = Mock()
    client.chat.completions.create.side_effect = list(results)

    def call():
        with patch("ocr_baseline.extraction.llm._client", return_value=client), \
                patch("ocr_baseline.extraction.llm.time.perf_counter", side_effect=[0.0, 2.0, 5.0, 9.0]):
            return extract_fields("Paracetamol 500mg", DRUG_PROFILE, "prompt", _config(provider))

    return client.chat.completions.create, call


def test_openrouter_disables_reasoning_and_uses_configured_max_tokens():
    create, call = _run(_resp())
    call()
    kwargs = create.call_args.kwargs
    assert kwargs["extra_body"] == {"usage": {"include": True}, "reasoning": {"enabled": False}}
    assert kwargs["max_tokens"] == 12345


def test_other_provider_gets_no_reasoning_parameter():
    create, call = _run(_resp(), provider="deepseek")
    call()
    assert "extra_body" not in create.call_args.kwargs


def test_invalid_json_is_retried_once_and_usage_is_summed():
    create, call = _run(_resp("{oops"), _resp(json.dumps({}), prompt=110, completion=30, cost=0.002))
    _, info = call()
    assert create.call_count == 2
    assert info == {"seconds": 5.0, "prompt_tokens": 210, "completion_tokens": 50,
                    "cost_usd": pytest.approx(0.003), "model": "routed-model"}


def test_invalid_json_twice_raises_with_summed_usage():
    create, call = _run(_resp("{oops"), _resp("{again"), _resp())
    with pytest.raises(LlmError, match="JSON không hợp lệ") as error:
        call()
    assert create.call_count == 2
    assert error.value.usage["prompt_tokens"] == 200
    assert error.value.usage["completion_tokens"] == 40
    assert error.value.usage["cost_usd"] == pytest.approx(0.002)
    assert error.value.usage["seconds"] == 5.0


def test_missing_cost_on_one_attempt_keeps_known_cost():
    _, call = _run(_resp("{oops", cost=None), _resp(cost=0.002))
    assert call()[1]["cost_usd"] == pytest.approx(0.002)


def test_truncated_output_is_not_retried():
    create, call = _run(_resp("{", finish="length"), _resp())
    with pytest.raises(LlmError, match="max_tokens"):
        call()
    assert create.call_count == 1


def test_truncated_retry_keeps_usage_of_both_attempts():
    _, call = _run(_resp("{oops"), _resp("{", finish="length"))
    with pytest.raises(LlmError, match="max_tokens") as error:
        call()
    assert error.value.usage["completion_tokens"] == 40


def _connection_error():
    return openai.APIConnectionError(request=httpx.Request("POST", "https://example.test"))


def test_api_error_is_not_retried():
    create, call = _run(_connection_error(), _resp())
    with pytest.raises(LlmUnavailableError) as error:
        call()
    assert create.call_count == 1
    assert error.value.usage is None


def test_api_error_on_retry_keeps_usage_of_first_attempt():
    _, call = _run(_resp("{oops"), _connection_error())
    with pytest.raises(LlmUnavailableError) as error:
        call()
    assert error.value.usage["prompt_tokens"] == 100
    assert error.value.usage["cost_usd"] == pytest.approx(0.001)
    assert error.value.usage["seconds"] == 5.0
