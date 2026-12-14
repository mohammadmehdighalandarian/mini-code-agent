"""Fake objects for tests. No network is used."""

from __future__ import annotations

import copy
from typing import Any


def fake_raw_response(content: str = "", tool_calls: list[dict[str, Any]] | None = None,
                      reasoning: str = "thinking...", hit: int = 0, miss: int = 100,
                      output: int = 50) -> dict[str, Any]:
    """A response in the same shape as the DeepSeek API returns."""
    message: dict[str, Any] = {"role": "assistant", "content": content,
                               "reasoning_content": reasoning}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {
        "choices": [{"message": message,
                     "finish_reason": "tool_calls" if tool_calls else "stop"}],
        "usage": {"prompt_tokens": hit + miss, "completion_tokens": output,
                  "prompt_cache_hit_tokens": hit, "prompt_cache_miss_tokens": miss},
    }


def tool_call(call_id: str, name: str, arguments: str) -> dict[str, Any]:
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": arguments}}


class FakeSDK:
    """Looks like openai.OpenAI(): has .chat.completions.create(**kwargs)."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []
        self.chat = self
        self.completions = self

    def create(self, **kwargs: Any) -> dict[str, Any]:
        # Copy now: the agent keeps adding to the same messages list later.
        self.requests.append(copy.deepcopy(kwargs))
        if not self.responses:
            raise AssertionError("FakeSDK has no more responses")
        return self.responses.pop(0)
