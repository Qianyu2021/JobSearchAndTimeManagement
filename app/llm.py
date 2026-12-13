import json
import re
from contextlib import AbstractContextManager
from typing import Protocol

import httpx

from app.config import Settings, get_settings
from app.prompts import PROMPTS, PromptOutputError


class LLMError(RuntimeError):
    pass


class LLMTimeoutError(LLMError):
    pass


class LLMRateLimitError(LLMError):
    pass


class LLMAuthenticationError(LLMError):
    pass


class LLMOutOfCreditError(LLMError):
    pass


class LLMProviderError(LLMError):
    pass


class LLMOutputError(LLMError):
    pass


class LLM(Protocol):
    def complete(self, prompt_name: str, **inputs: object) -> dict: ...


_DEFAULTS = {
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "anthropic": ("https://api.anthropic.com/v1", "claude-haiku-4-5"),
    "ollama": ("http://localhost:11434", "llama3.2"),
    "openai-compatible": (None, None),
}


def _reject_non_json_constant(_value: str) -> None:
    raise ValueError("Non-standard JSON number")


_DECODER = json.JSONDecoder(parse_constant=_reject_non_json_constant)


def parse_json_object(reply: str) -> dict:
    match = re.search(r"[{\[]", reply)
    if not match:
        raise PromptOutputError("Reply must contain a JSON object")
    try:
        # Start at the first container so a truncated object cannot pass as an inner object.
        output, end = _DECODER.raw_decode(reply, match.start())
    except (ValueError, RecursionError):
        raise PromptOutputError("Reply contains invalid or incomplete JSON") from None
    if not isinstance(output, dict):
        raise PromptOutputError("Top-level JSON value must be an object")
    if reply[end:].lstrip().startswith(("{", "[")):
        raise PromptOutputError("Reply must contain only one JSON object")
    return output


class JSONLLM:
    def complete(self, prompt_name: str, **inputs: object) -> dict:
        prompt = PROMPTS[prompt_name]
        messages = prompt.messages(inputs)
        reply = self._request(prompt_name, messages)
        try:
            return prompt.check(parse_json_object(reply), inputs)
        except PromptOutputError as first_error:
            repair = [
                *messages,
                {
                    "role": "assistant",
                    "content": reply if reply.strip() else "(empty reply)",
                },
                {
                    "role": "user",
                    "content": f"Correct the JSON output. Error: {first_error}. "
                    "Return only the corrected JSON object.",
                },
            ]
        reply = self._request(prompt_name, repair)
        try:
            return prompt.check(parse_json_object(reply), inputs)
        except PromptOutputError as second_error:
            raise LLMOutputError(
                f"{prompt_name}: invalid output after repair: {second_error}"
            ) from None

    def _request(self, prompt_name: str, messages: list[dict[str, str]]) -> str:
        raise NotImplementedError


class LLMClient(JSONLLM, AbstractContextManager):
    def __init__(
        self, settings: Settings | None = None, *, client: httpx.Client | None = None
    ):
        settings = settings if settings is not None else get_settings()
        self.provider = settings.llm_provider
        base, model = _DEFAULTS[self.provider]
        self.base_url = (settings.llm_base_url or base or "").rstrip("/")
        self.model = settings.llm_model or model
        if not self.base_url or not self.model:
            raise LLMProviderError("Set LLM_BASE_URL and LLM_MODEL for this provider")
        self._api_key = (
            settings.llm_api_key.get_secret_value() if settings.llm_api_key else ""
        )
        if self.provider in {"openai", "anthropic"} and not self._api_key:
            raise LLMAuthenticationError(f"Set LLM_API_KEY for {self.provider}")
        self._timeout = settings.llm_timeout_seconds
        self._owns_client = client is None
        self._client = client if client is not None else httpx.Client()

    def __exit__(self, *exc_info):
        self.close()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _request(self, prompt_name: str, messages: list[dict[str, str]]) -> str:
        headers: dict[str, str] = {}
        payload: dict = {"model": self.model, "messages": messages}
        if self.provider == "anthropic":
            path = "/messages"
            headers = {"x-api-key": self._api_key, "anthropic-version": "2023-06-01"}
            payload.update(
                system=messages[0]["content"], messages=messages[1:], max_tokens=4096
            )
        else:
            if self._api_key:
                headers["Authorization"] = f"Bearer {self._api_key}"
            if self.provider == "ollama":
                path = "/api/chat"
                payload.update(format="json", stream=False)
            else:
                path = "/chat/completions"
                if self.provider == "openai":
                    payload["response_format"] = {"type": "json_object"}

        try:
            response = self._client.post(
                self.base_url + path,
                json=payload,
                headers=headers,
                timeout=self._timeout,
            )
        except httpx.TimeoutException:
            raise LLMTimeoutError(f"{self.provider}: request timed out") from None
        except (httpx.RequestError, httpx.InvalidURL):
            raise LLMProviderError(f"{self.provider}: request failed") from None

        if not response.is_success:
            raise self._response_error(response)
        return self._read_reply(response)

    def _read_reply(self, response: httpx.Response) -> str:
        try:
            body = response.json()
            if self.provider == "anthropic":
                reply = "".join(
                    block["text"]
                    for block in body["content"]
                    if block["type"] == "text"
                )
            elif self.provider == "ollama":
                reply = body["message"]["content"]
            else:
                reply = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMProviderError(
                f"{self.provider}: invalid response envelope"
            ) from None
        if reply is None:
            return ""
        if not isinstance(reply, str):
            raise LLMProviderError(f"{self.provider}: invalid response content")
        return reply

    def _response_error(self, response: httpx.Response) -> LLMError:
        try:
            body = response.json()
        except ValueError:
            body = {}
        error = body.get("error") if isinstance(body, dict) else None
        values = (
            {str(error.get("code", "")), str(error.get("type", ""))}
            if isinstance(error, dict)
            else set()
        )
        message = str(error.get("message", "")) if isinstance(error, dict) else ""
        status = response.status_code
        if (
            status == 402
            or values
            & {
                "insufficient_quota",
                "insufficient_credits",
                "billing_hard_limit_reached",
            }
            or "credit balance is too low" in message.lower()
        ):
            return LLMOutOfCreditError(f"{self.provider}: out of API credit")
        if status in {401, 403}:
            return LLMAuthenticationError(
                f"{self.provider}: API key rejected or lacks access"
            )
        if status == 429:
            return LLMRateLimitError(f"{self.provider}: rate limit exceeded")
        if status in {408, 504}:
            return LLMTimeoutError(f"{self.provider}: request timed out")
        return LLMProviderError(f"{self.provider}: HTTP {status}")
