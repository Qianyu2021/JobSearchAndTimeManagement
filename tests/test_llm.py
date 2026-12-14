import json

import httpx
import pytest

from app.config import Settings
from app.llm import (
    LLMAuthenticationError,
    LLMClient,
    LLMOutOfCreditError,
    LLMOutputError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from tests.fake_llm import FakeLLM

PROMPT = "careers_jobs"
INPUTS = {"page_text": "Example careers page", "url": "https://example.invalid"}
VALID = {"jobs": []}


@pytest.mark.parametrize(
    ("provider", "base", "path", "envelope"),
    [
        (
            "openai",
            None,
            "https://api.openai.com/v1/chat/completions",
            {"choices": [{"message": {"content": '{"jobs":[]}'}}]},
        ),
        (
            "anthropic",
            None,
            "https://api.anthropic.com/v1/messages",
            {
                "content": [
                    {"type": "text", "text": '{"jobs":'},
                    {"type": "text", "text": "[]}"},
                ]
            },
        ),
        (
            "ollama",
            None,
            "http://localhost:11434/api/chat",
            {"message": {"content": '{"jobs":[]}'}},
        ),
        (
            "openai-compatible",
            "https://example.invalid/custom/v1/",
            "https://example.invalid/custom/v1/chat/completions",
            {"choices": [{"message": {"content": '{"jobs":[]}'}}]},
        ),
    ],
)
def test_provider_requests_and_responses(provider, base, path, envelope):
    def handler(request):
        assert request.method == "POST"
        assert str(request.url) == path
        assert request.headers["content-type"] == "application/json"
        assert request.extensions["timeout"]["read"] == 7
        payload = json.loads(request.content)
        assert payload["model"] == "test-model"
        if provider == "anthropic":
            assert request.headers["x-api-key"] == "test-key"
            assert request.headers["anthropic-version"] == "2023-06-01"
            assert "current job openings" in payload["system"]
            assert payload["max_tokens"] > 0
        else:
            assert payload["messages"][0]["role"] == "system"
            assert "current job openings" in payload["messages"][0]["content"]
            if provider == "ollama":
                assert "authorization" not in request.headers
                assert payload["format"] == "json"
                assert payload["stream"] is False
            else:
                assert request.headers["authorization"] == "Bearer test-key"
            if provider == "openai":
                assert payload["response_format"] == {"type": "json_object"}
            if provider == "openai-compatible":
                assert "response_format" not in payload
        assert payload["messages"][-1]["role"] == "user"
        assert json.loads(payload["messages"][-1]["content"]) == INPUTS
        return httpx.Response(200, json=envelope)

    settings = Settings(
        llm_provider=provider,
        llm_model="test-model",
        llm_base_url=base,
        llm_api_key=None if provider == "ollama" else "test-key",
        llm_timeout_seconds=7,
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        with LLMClient(settings, client=http) as llm:
            assert llm.complete(PROMPT, **INPUTS) == VALID
        assert not http.is_closed


@pytest.mark.parametrize(
    "reply",
    [
        '{"jobs":[]}',
        '```json\n{"jobs":[]}\n```',
        'Here are the jobs: {"jobs":[]}',
        '{"jobs":[]} No jobs were found.',
        'Result: {"jobs":[]} End of result.',
    ],
)
def test_valid_json_variations(reply):
    llm = FakeLLM({PROMPT: [reply]})

    assert llm.complete(PROMPT, **INPUTS) == VALID
    assert [call.name for call in llm.calls] == [PROMPT]


@pytest.mark.parametrize(
    ("invalid", "error"),
    [
        ('{"jobs":[{"jobs":[]}', "invalid or incomplete JSON"),
        ("", "must contain a JSON object"),
        ("[]", "Top-level JSON value must be an object"),
        ('{"jobs": null}', "jobs: list_type"),
        ('{"jobs":[]} {"jobs":[]}', "only one JSON object"),
        ('{"jobs":NaN}', "invalid or incomplete JSON"),
    ],
)
def test_bad_json_or_schema_is_repaired_once(invalid, error):
    llm = FakeLLM({PROMPT: [invalid, VALID]})

    assert llm.complete(PROMPT, **INPUTS) == VALID
    assert [call.name for call in llm.calls] == [PROMPT, PROMPT]
    original, repair = [call.messages for call in llm.calls]
    assert repair[:-2] == original
    assert repair[-2] == {"role": "assistant", "content": invalid or "(empty reply)"}
    assert repair[-1]["role"] == "user"
    assert error in repair[-1]["content"]


def test_second_invalid_result_raises_typed_error_without_reply():
    llm = FakeLLM({PROMPT: ["", "synthetic private text"]})

    with pytest.raises(LLMOutputError, match="invalid output after repair") as raised:
        llm.complete(PROMPT, **INPUTS)
    assert "synthetic private text" not in str(raised.value)
    assert len(llm.calls) == 2


def test_fake_scripts_by_prompt_name_and_records_prompt_inputs():
    llm = FakeLLM({"funding_news": [{"items": []}], PROMPT: [VALID]})

    assert llm.complete(PROMPT, **INPUTS) == VALID
    assert llm.complete("funding_news", items=[]) == {"items": []}
    assert [call.name for call in llm.calls] == [PROMPT, "funding_news"]
    assert json.loads(llm.calls[0].messages[-1]["content"]) == INPUTS
    assert json.loads(llm.calls[1].messages[-1]["content"]) == {"items": []}


@pytest.mark.parametrize(
    ("status", "error_body", "error_type"),
    [
        (None, None, LLMTimeoutError),
        (504, {}, LLMTimeoutError),
        (429, {"type": "rate_limit_error"}, LLMRateLimitError),
        (401, {"code": "invalid_api_key"}, LLMAuthenticationError),
        (402, {}, LLMOutOfCreditError),
        (429, {"code": "insufficient_quota"}, LLMOutOfCreditError),
        (400, {"message": "Your credit balance is too low"}, LLMOutOfCreditError),
    ],
)
def test_provider_errors_are_typed_and_do_not_retry(status, error_body, error_type):
    calls = []

    def handler(request):
        calls.append(request)
        if status is None:
            raise httpx.ReadTimeout("sensitive details", request=request)
        return httpx.Response(status, json={"error": error_body})

    settings = Settings(
        llm_provider="openai",
        llm_api_key="test-key",
        llm_base_url="https://example.invalid",
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        llm = LLMClient(settings, client=http)
        with pytest.raises(error_type) as raised:
            llm.complete(PROMPT, **INPUTS)
    assert "sensitive details" not in str(raised.value)
    assert "test-key" not in str(raised.value)
    assert len(calls) == 1
