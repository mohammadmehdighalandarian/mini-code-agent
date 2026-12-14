"""DeepSeek client: one model call, tool calls, token usage and cost.

DeepSeek speaks the OpenAI format, so we use the openai Python SDK with a
different base_url.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol

from agent.config import PEAK_MULTIPLIER, AgentConfig, Price, is_peak, price_for


class BudgetExceeded(Exception):
    """Raised BEFORE a call that could pass the budget."""


# ---------------------------------------------------------------------------
# Data we get back from one call
# ---------------------------------------------------------------------------

@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON text, as the model wrote it


@dataclass
class Usage:
    cache_hit: int = 0
    cache_miss: int = 0
    output: int = 0
    reasoning: int = 0  # part of output

    @property
    def input(self) -> int:
        return self.cache_hit + self.cache_miss


@dataclass
class ModelResponse:
    content: str
    reasoning_content: str
    tool_calls: list[ToolCall]
    usage: Usage
    finish_reason: str = ""

    def to_message(self) -> dict[str, Any]:
        """The assistant message for the history.

        With tools and thinking mode, DeepSeek needs the reasoning_content of
        every earlier assistant message, or it returns HTTP 400. So we keep it.
        """
        message: dict[str, Any] = {"role": "assistant", "content": self.content}
        if self.reasoning_content:
            message["reasoning_content"] = self.reasoning_content
        if self.tool_calls:
            message["tool_calls"] = [
                {"id": c.id, "type": "function",
                 "function": {"name": c.name, "arguments": c.arguments}}
                for c in self.tool_calls
            ]
        return message


def parse_usage(raw: Any) -> Usage:
    """Read token usage from a response.

    DeepSeek sends prompt_cache_hit_tokens and prompt_cache_miss_tokens.
    Some gateways send the OpenAI form (prompt_tokens_details.cached_tokens)
    instead. We accept both.
    """
    data = _as_dict(raw)
    prompt = int(data.get("prompt_tokens") or 0)
    hit = data.get("prompt_cache_hit_tokens")
    if hit is None:
        hit = _as_dict(data.get("prompt_tokens_details")).get("cached_tokens") or 0
    miss = data.get("prompt_cache_miss_tokens")
    if miss is None:
        miss = max(prompt - int(hit), 0)
    reasoning = _as_dict(data.get("completion_tokens_details")).get("reasoning_tokens") or 0
    return Usage(cache_hit=int(hit), cache_miss=int(miss),
                 output=int(data.get("completion_tokens") or 0), reasoning=int(reasoning))


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return dict(vars(value))


def parse_response(raw: Any) -> ModelResponse:
    """Turn an SDK response (or a dict) into a ModelResponse."""
    data = _as_dict(raw)
    choice = data["choices"][0]
    message = _as_dict(choice.get("message"))
    calls = [
        ToolCall(id=c["id"], name=c["function"]["name"], arguments=c["function"].get("arguments") or "{}")
        for c in (message.get("tool_calls") or [])
    ]
    return ModelResponse(
        content=message.get("content") or "",
        reasoning_content=message.get("reasoning_content") or "",
        tool_calls=calls,
        usage=parse_usage(data.get("usage")),
        finish_reason=choice.get("finish_reason") or "",
    )


# ---------------------------------------------------------------------------
# Cost tracking
# ---------------------------------------------------------------------------

def call_cost(usage: Usage, price: Price, peak: bool) -> float:
    factor = PEAK_MULTIPLIER if peak else 1.0
    return factor * (usage.cache_hit * price.cache_hit
                     + usage.cache_miss * price.cache_miss
                     + usage.output * price.output) / 1_000_000


@dataclass
class CallRecord:
    phase: str
    usage: Usage
    cost: float
    peak: bool


@dataclass
class CostTracker:
    model: str
    budget_usd: float
    records: list[CallRecord] = field(default_factory=list)

    @property
    def price(self) -> Price:
        return price_for(self.model)

    @property
    def total_cost(self) -> float:
        return sum(r.cost for r in self.records)

    def totals(self) -> Usage:
        total = Usage()
        for r in self.records:
            total.cache_hit += r.usage.cache_hit
            total.cache_miss += r.usage.cache_miss
            total.output += r.usage.output
            total.reasoning += r.usage.reasoning
        return total

    def cost_by_phase(self) -> dict[str, float]:
        result: dict[str, float] = {}
        for r in self.records:
            result[r.phase] = result.get(r.phase, 0.0) + r.cost
        return result

    def worst_case_cost(self, input_tokens: int, max_tokens: int, when: datetime | None = None) -> float:
        """Cost of the next call if nothing is cached and the output is max length."""
        worst = Usage(cache_miss=input_tokens, output=max_tokens)
        return call_cost(worst, self.price, is_peak(when))

    def check_budget(self, input_tokens: int, max_tokens: int, when: datetime | None = None) -> None:
        """Raise BudgetExceeded if the next call could pass the budget."""
        worst = self.worst_case_cost(input_tokens, max_tokens, when)
        if self.total_cost + worst > self.budget_usd:
            raise BudgetExceeded(
                f"Stopped before the next call: spent {self.total_cost:.4f} USD, the next call "
                f"could cost up to {worst:.4f} USD, budget is {self.budget_usd:.2f} USD.")

    def record(self, phase: str, usage: Usage, when: datetime | None = None) -> CallRecord:
        peak = is_peak(when)
        rec = CallRecord(phase=phase, usage=usage, cost=call_cost(usage, self.price, peak), peak=peak)
        self.records.append(rec)
        return rec


def estimate_tokens(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> int:
    """Rough upper estimate of input tokens: 1 token per 3 characters."""
    text = json.dumps(messages, ensure_ascii=False) + json.dumps(tools or [], ensure_ascii=False)
    return len(text) // 3 + 1


# ---------------------------------------------------------------------------
# The client
# ---------------------------------------------------------------------------

class ChatClient(Protocol):
    """Anything that can answer a chat request. Tests use a fake one."""

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None,
                 phase: str) -> ModelResponse: ...


class DeepSeekClient:
    """Real client. Checks the budget before each call and records the cost after."""

    def __init__(self, api_key: str, config: AgentConfig, tracker: CostTracker,
                 sdk_client: Any | None = None) -> None:
        self.config = config
        self.tracker = tracker
        if sdk_client is None:
            from openai import OpenAI  # imported here so tests do not need it

            sdk_client = OpenAI(api_key=api_key, base_url=config.base_url,
                                timeout=config.request_timeout_s, max_retries=config.max_retries)
        # The key lives only inside the SDK object, in memory.
        self._sdk = sdk_client

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None,
                 phase: str) -> ModelResponse:
        self.tracker.check_budget(estimate_tokens(messages, tools), self.config.max_tokens)

        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "max_tokens": self.config.max_tokens,
        }
        if tools:
            kwargs["tools"] = tools
        if self.config.thinking:
            kwargs["reasoning_effort"] = self.config.reasoning_effort
            kwargs["extra_body"] = {"thinking": {"type": "enabled"}}
        else:
            kwargs["extra_body"] = {"thinking": {"type": "disabled"}}

        raw = self._sdk.chat.completions.create(**kwargs)
        response = parse_response(raw)
        self.tracker.record(phase, response.usage, datetime.now(timezone.utc))
        return response
