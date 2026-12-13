import json
from collections import deque
from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass

from app.llm import JSONLLM


@dataclass(frozen=True)
class RecordedPrompt:
    name: str
    messages: list[dict[str, str]]


class FakeLLM(JSONLLM):
    def __init__(self, replies: Mapping[str, Iterable[dict | str | Exception]]):
        self.replies = {name: deque(series) for name, series in replies.items()}
        self.calls: list[RecordedPrompt] = []

    def _request(self, prompt_name: str, messages: list[dict[str, str]]) -> str:
        self.calls.append(RecordedPrompt(prompt_name, deepcopy(messages)))
        if not self.replies.get(prompt_name):
            raise AssertionError(f"No remaining scripted reply for {prompt_name!r}")
        reply = self.replies[prompt_name].popleft()
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)
